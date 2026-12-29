"""Safety controls for the post-study wrapper. Does not touch study directories."""
import sys
from pathlib import Path

import pytest
sys.path.insert(0, str(Path(__file__).resolve().parent))
import copy_guard as g
from verified_marking import resistance
from test_synthetic_triple import intact, damaged, BOM, SITES
from test_staged import drawn, BILL


def run(tmp_path, pair, raw):
    g.gate.snapshot(tmp_path/"input", pair)
    (tmp_path/"parts").write_bytes(raw)
    g.save(tmp_path/"meta", dict(revision="v1",files=g.stamp(pair),assembly=g.sha(raw)))
    res = g.review(tmp_path/"input",tmp_path/"parts",tmp_path/"review",tmp_path/"meta")
    assert g.read(tmp_path/"input")==pair
    assert not g.obj(tmp_path/"review/decision.json")["productionRelease"]
    return res


def test_geometry_without_placement_never_escapes(tmp_path):
    result = run(tmp_path, damaged(intact()), BOM)
    assert not result["allow"] and "unverified physical pose" in result["holds"]
    assert not (tmp_path/"review/review-copy").exists()
    assert not (tmp_path/"review/accepted").exists()
    assert g.obj(tmp_path/"review/review/audit.json")["edits"] == list(reversed(SITES))


def test_unmodified(tmp_path):
    assert not run(tmp_path,drawn(False,"2k","10k"),BILL)["allow"]


def test_attested_edit(tmp_path):
    pair=drawn(False,"2k","10k")
    for ext in pair:
        pair[ext]=pair[ext].replace(b'value="2k"',b'value="82k"')
    result=run(tmp_path,pair,BILL)
    assert result["allow"]
    assert g.read(tmp_path/"review/review-copy") != pair


def test_singleton_registration_rechecks_the_face(monkeypatch):
    fixture = dict(strong=True,transform={"dx":0},x=1.,y=2.,rotation=90.,side="front",q=500.,
                   package="R",localConflict=False,anchors=4,conflicts=0)
    pair = {"sch":b'<x><parts><part name="R1"/></parts></x>',
            "brd":b'<x><elements><element name="R1" x="1" y="2" package="R" rot="R90"/></elements></x>'}
    geometry = dict(strict=True, usedPlacement=True, orientations=1, ref="R1",sheetEvidence={"calibrated":True})
    event=dict(geometry=geometry,registration=fixture)
    def witness(sides, masked):
        assert b'R1' not in masked["brd"] and b'R1' not in masked["sch"]
        return {"R1":fixture}
    monkeypatch.setattr(g.placement,"register",witness)
    assert g.registered(event, pair, {}, "R1", {"q":500.})
    assert not g.registered(event, pair, {}, "R1", {"q":400.})
    for field,value in [("side","back"),("rotation",180.),("x",1.1),("package","R2"),("anchors",0)]:
        old = fixture[field]
        fixture[field]=value
        assert not g.registered(event,pair,{},"R1",{"q":500.})
        fixture[field]=old
    geometry["orientations"]=2
    assert not g.registered(event,pair,{},"R1",{"q":500.})


@pytest.mark.parametrize("text", ("10kΩ","10kΩ","10k"))
def test_same_units(text):
    assert resistance(text)==10000


@pytest.mark.parametrize("text", ("b10k","-10k","10kΩΩ","10μF","10kΩ1","?10k"))
def test_reject_suspicious_unit(text):
    assert resistance(text) is None
