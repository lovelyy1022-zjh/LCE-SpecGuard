from pathlib import Path
import sys

import pytest

from review import Catalog, NANO, PRIVATE, inventory, report
from agent import ROOT, HERE, Review, save, legacy, write_run
from run import Replay, read
from test_integrated import Stub


@pytest.mark.parametrize("p", list(NANO))
@pytest.mark.skipif(not all((PRIVATE/(k[:-1]+".html")).exists() for k in NANO), reason="local manufacturer pages required")
def test_exact(p, tmp_path):
    q = Catalog().lookup(dict(name=p))
    assert q["manufacturerVerified"] and q["valueV"] == 50.0
    assert Catalog().lookup(dict(name=p, manufacturer="other"))["status"] == "conflict"
    assert Catalog().lookup(dict(name=p, value="10uF"))["status"] == "conflict"
    assert Catalog().lookup(dict(name=p[:-1]))["valueV"] is None
    src = p[:-1]+".html"
    (tmp_path/src).write_bytes((PRIVATE/src).read_bytes()+b"x")
    assert Catalog(tmp_path).lookup(dict(name=p))["status"] == "tampered"


@pytest.mark.skipif(not all((PRIVATE/(k[:-1]+".html")).exists() for k in NANO), reason="local manufacturer pages required")
def test_inventory_originals():
    for p, wanted in zip(sorted((ROOT/"frozen").glob("*/input.json")), (1,0,7), strict=True):
        inv = inventory(p.read_bytes())
        assert sum(x["manufacturerVerified"] for x in inv["components"]) == wanted
        assert not inv["executed"]
        assert all(x["identity"]["manufacturerPart"] in report(inv) for x in inv["components"])


@pytest.mark.skipif(not all((PRIVATE/(k[:-1]+".html")).exists() for k in NANO), reason="local manufacturer pages required")
def test_supplement_review(tmp_path):
    raw = (ROOT/"frozen/case3_555_breathing/input.json").read_bytes()
    answer = dict(at1="U4.4",count1="0",verdict1="missing_input_capacitor")
    client = Stub(answer)
    client.mode = "local-single"
    run = Review(raw,client,Catalog()).review()
    assert not run["executed"] and not run["failures"]
    assert any(x["source"]["valueV"]==50 for r in run["ratings"].values() for x in r["items"])
    folder = tmp_path/"wire"
    folder.mkdir()
    run["catalogVersion"] = "09.supplement.1"
    write_run(folder,run)
    import json
    save(folder/"001_identity.json",dict(request=None,label="identity",status=200,
         raw=json.dumps(dict(models=[dict(name=legacy.EXPECTED_MODEL,digest=legacy.EXPECTED_DIGEST)]))))
    for i,item in enumerate(run["requests"],2):
        save(folder/f"{i:03d}_{item['label']}.json",dict(request=item["request"],label=item["label"],
             status=200,raw=json.dumps(dict(model=legacy.EXPECTED_MODEL,done=True,done_reason="stop",
                                            message=dict(content=item["raw"])))))
    from unittest.mock import patch
    from review import main
    target = tmp_path/"restored"
    with patch.object(sys,"argv",["check","--input",str(ROOT/"frozen/case3_555_breathing/input.json"),
                                  "--replay",str(folder),"--out",str(target)]):
        assert main()==0
        with pytest.raises(FileExistsError):
            main()
    assert read(target/"review.json")==read(folder/"review.json")
