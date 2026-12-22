from copy import deepcopy
from pathlib import Path
import pytest
from review_safe import render, separate, main
from manual import PENDING, HIGH, HERE, read, review
from catalog09 import TIMER, DOCS


def test_downgrade_only_unverified_claims():
    run=review((HERE/"boards/m01.json").read_bytes())
    item=next(r for r in run["items"] if r["source"]=="pending")
    item.update(source="model",final=dict(driver="U2.5",receivers=["U4.1"],exposed=["U4.1"],verdict=HIGH))
    original=deepcopy(run)
    out=separate(run)
    assert run==original
    for x,y in zip(run["items"],out["items"],strict=True):
        if x["source"]=="model":
            assert y["final"]["verdict"]==PENDING and y["modelSuggestion"]==x["final"]
        else:
            assert x==y
    assert "未发出警报" in render(out)


@pytest.mark.parametrize("condition,prediction,expected",[
    ("above_CONT","高",False),("above_CONT","低",True),("below_half_CONT",None,None)])
def test_timer_advisory(condition,prediction,expected):
    run=review((HERE/"boards/m02.json").read_bytes())
    run["timers"]=[dict(condition=condition,prediction=prediction,net="T",at="U1.2",
                        page=3,revision=DOCS[TIMER]["revision"])]
    out=separate(run)
    assert out["timers"][0]["agreement"] is expected
    assert "没有采集实际波形" in render(out)


def test_safe_offline_cli_no_overwrite(tmp_path,monkeypatch):
    dest=tmp_path/"test"
    monkeypatch.setattr("sys.argv",["review_safe.py","--input",str(HERE/"boards/m01.json"),"--out",str(dest)])
    assert main()==0 and not read(dest/"review.json")["requests"]
    with pytest.raises(FileExistsError):
        main()
