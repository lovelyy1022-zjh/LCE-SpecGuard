"""Isolated fixtures for the model-to-circuit handoff and transaction boundary."""
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from field_facts import analyze, anchors, decide, read
from field_request import batch, one, payload, sol
from field_repair import publish
from lce_specguard.field_constraints import exercise, quantity, verify_constraints
from test_blind_field09 import fixture
from trace_call import trace


def answer():
    return dict(function="RC",rules=[dict(refs=["R1"],role="pullup",unit="ohm",min=500,max=50000),
        dict(refs=["R3"],role="series",unit="ohm",min=50,max=500),
        dict(refs=["C2"],role="decoupling",unit="pF",min=1000,max=1000000)],alerts=[])


@pytest.fixture
def pair(monkeypatch):
    # The minimal fixture has no drawing library for free-end matching.
    monkeypatch.setattr(anchors,"candidates",lambda doc:{})
    return fixture()


@pytest.mark.parametrize("kind,text,value",[
    ("R","4K7",4700),("R","0R",0),("C","100nF",100000),("C","1µF",1000000),
    ("C","100",None),("R","47pF",None),("C","1uF / 10V",None),("R","1e10",None)])
def test_quantity(kind,text,value):
    assert quantity(text,kind)==value


def test_ideal_probe():
    assert exercise("R",quantity("10k","R"),["X","G"])=={"A_at_1V":"1/10000"}
    assert exercise("C",quantity("100nF","C"),["X","G"])=={"s_at_1ohm":"1/10000000"}
    assert exercise("C",quantity("100nF","C"),["G","G"]) is None


def test_groups(pair):
    facts,parts,_ = analyze(pair)
    a = answer()
    r = verify_constraints(parts,a["rules"])
    assert all(v["state"]=="inside" for v in r.values())
    a["rules"][0]["unit"] = "pF"
    a["rules"].append(a["rules"][1])
    r = verify_constraints(parts,a["rules"])
    assert r["R1"]["state"]==r["R3"]["state"]=="unknown"
    raw = json.loads(payload(facts))
    assert raw["reasoning_effort"]=="medium"
    assert "truth" not in raw["messages"][1]["content"]


def test_single_sided_and_reversible(pair,tmp_path):
    changed = dict(pair,brd=pair["brd"].replace(b"4.7k",b"1M"))
    p = tmp_path/"copy"
    result = publish(changed,answer(),p)
    assert result["sites"]==["value:R1"] and result["written"]
    assert result["post"]["undoMatches"]
    assert analyze(read(p))[1]["R1"]["pcb"]=="4.7k"
    with pytest.raises(FileExistsError):
        publish(changed,answer(),p)


def test_missing_pad_and_withheld_branch(pair,tmp_path):
    import xml.etree.ElementTree as ET
    doc = ET.fromstring(pair["brd"])
    net = doc.find(".//signal")
    net.remove(net.find("contactref"))
    changed = dict(pair,brd=ET.tostring(doc))
    r = publish(changed,answer(),tmp_path/"first")
    assert r["written"] and r["sites"]==["open:R1.1"]
    a = answer()
    a["rules"].pop(0)
    r = publish(changed,a,tmp_path/"second")
    assert not r["written"] and r["review"] and not (tmp_path/"second"/"board.brd").exists()
    assert (tmp_path/"second"/"draft.brd").exists()


def test_unverified_suggestion_cannot_write(pair,tmp_path):
    a = answer()
    a["alerts"] = [dict(kind="common",ref="R1",pad="")]
    r = publish(pair,a,tmp_path/"copy")
    assert r["review"] and not r["written"] and not r["sites"]
    a["rules"][0]["max"] = 1000
    r = publish(pair,a,tmp_path/"other")
    assert r["review"] and r["sites"]==["common:R1"] and not r["written"]


def test_anonymous_trace():
    c = dict(id="8"*16,sameNet=False,sameLayer=True,sameWidth=False,freeEnds=True,collinear=False,
             gapMil=100,widthMil=None,drcTracks=2)
    data = dict(snapshot="a"*64,openTracks=2,candidates=[c])
    trace(data)
    c["sameWidth"]=True
    with pytest.raises(ValueError):
        trace(data)
    c.update(widthMil=20,project="anything")
    with pytest.raises(ValueError):
        trace(data)


def test_pending_is_not_retried(tmp_path,monkeypatch):
    monkeypatch.setattr(sol,"send_once",lambda *_:pytest.fail("unexpected network"))
    (tmp_path/"trial.started").write_text("pending")
    with pytest.raises(RuntimeError):
        batch({"trial":b"unread"},tmp_path,1)
    with pytest.raises(ValueError):
        batch({"../oops":b""},tmp_path)
    with pytest.raises(FileNotFoundError):
        one(tmp_path/"missing.json",b"",False)
