"""Recompute metrics and exercise failure paths on the public ledger, no local inputs."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys
import pytest

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import recount_trial
import view_trial


@pytest.fixture(scope="module")
def ledger():
    return json.loads((HERE/"report.json").read_bytes())


def test_ledger(ledger):
    counters=recount_trial.check(ledger)
    assert ledger["baseline"]=="af2abc8 C"
    for name,digest in ledger["rules"]["files"].items():
        assert sha256((HERE/name).read_bytes().replace(b"\r\n",b"\n")).hexdigest()==digest
    for name in ("release_run.py","joint_release.py","order_release.py"):
        assert sha256((HERE.parent/"release09"/name).read_bytes().replace(
            b"\r\n",b"\n")).hexdigest()==ledger["source"]["../release09/"+name]
    assert counters["strata"]["main"]["C"]["locations"]==360
    assert counters["strata"]["residual"]["C"]["faults"]==36
    assert counters["strata"]["templateFree"]["independentSites"]==3
    assert counters["strata"]["triple"]["C"]["cases"]==48
    for x in ledger["rows"]:
        if x["group"]=="residual":
            assert x["residual"]==x["C"]["sites"]
        if x["C"]["written"]:
            assert not x["blocked"] and x["C"]["reviewed"] and x["C"]["offered"]
        if x["geometric"]["materialized"]:
            assert not x["C"]["written"] and x["C"]["preview"]


@pytest.mark.parametrize("problem",["summary","cost","drift","invent","approval","label","local","receipt"])
def test_corrupt_ledger(ledger,problem):
    d=deepcopy(ledger)
    first=d["rows"][0]
    if problem=="summary":
        d["summary"]["main"]["C"]["locations"]+=1
    elif problem=="cost":
        d["fees"]["usd"]="0.00000001"
    elif problem=="drift":
        first["census"]+=1
    elif problem=="invent":
        first["B"]["sites"].append("lost:R999")
    elif problem=="approval":
        first["C"]["written"]=True
        first["blocked"]=["lost:R999"]
    elif problem=="label":
        first["truth"].append("lost:R999")
    elif problem=="local":
        first["localHits"].append("lost:R999")
    else:
        first["shared"]["mask99"]="no such receipt"
    with pytest.raises(ValueError):
        recount_trial.check(d)


def test_safe_local_html(ledger,tmp_path):
    src=tmp_path/"input.json"
    doc=deepcopy(ledger)
    doc["rows"][0]["countercheck"]="</script><b>bad</b>"
    src.write_text(json.dumps(doc),encoding="utf8")
    output=tmp_path/"result.html"
    view_trial.build(src,output)
    written=output.read_text("utf8")
    for key in ("拦下旧版误修","全板独立复检","connect-src 'none'","保留同一批候选"):
        assert key in written
    assert "</script><b>bad</b>" not in written and "__PAYLOAD__" not in written
    with pytest.raises(FileExistsError):
        view_trial.build(src,output)
