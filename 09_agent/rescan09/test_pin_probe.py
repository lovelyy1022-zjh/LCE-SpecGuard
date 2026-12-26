"""Post-trial pin evidence and ledger-integrity checks."""
import json
from pathlib import Path
import sys
import pytest

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from pin_probe import role_for, rate, omitted_value
from scan_inputs import core
from scan_driver import stamp, sha
from scan_score import verify_report
from scan_effect import tally
from independent import recompute
from view_scan import render


@pytest.mark.parametrize("name,kind,flag",[
    ("10K-1%","R",True), (".1UF-CER","C",True), ("1K-1%","R",True),
    ("0402-RES","R",False), ("CAP","C",False), ("RESISTOR","R",False)])
def test_hints(name,kind,flag):
    assert omitted_value(kind,name)==flag


def test_pin_corroboration_and_dissent():
    pins=[[("PB1(NRST)","A"),("VCC","B")]]
    guess=dict(basis="device_function",preferred=4700,role="pullup",low=2000,high=10000)
    alt=dict(basis="pin",value=4700,role="pullup")
    assert rate("R",["A","B"],pins,guess,alt)==4700
    assert not rate("R",["A","B"],pins,guess,dict(alt,value=10000))
    assert not rate("R",["A","B"],[[("RESET","A")],[("VCC","B")]],guess,alt)
    assert not role_for("C",["A","B"],pins)
    assert role_for("C",["A","B"],[[("VDDCORE","B"),("VSS","A")]])=="decoupling"


def test_recomputed_ledger():
    report=json.loads((HERE/"report.json").read_bytes())
    verify_report(report)
    assert report["audit"]["code"]==core() and report["revision"]["code"]==stamp()
    for path,digest in report["repair"].items():
        assert sha((HERE/path).read_bytes().replace(b"\r\n",b"\n"))==digest
    stats=recompute(report)
    family=json.loads((HERE/"family_check.json").read_bytes())
    assert sorted(family["omit"])==stats["nine"]["excluded"]
    assert sorted(family["omitIncludingPlatform"])==stats["eight"]["excluded"]
    effect=json.loads((HERE/"scan_effect.json").read_bytes())
    assert effect["seal"]==report["seal"]
    for name in ("main","residual"):
        assert effect["stats"][name]==tally([r for r in report["rows"] if r["group"]==name])
    page=render(report)
    assert not any(tag in page for tag in ("__ROWS__","__NINE__","__EIGHT__"))
    report["rows"][0]["bill"]="30"
    with pytest.raises(ValueError):
        verify_report(report)
