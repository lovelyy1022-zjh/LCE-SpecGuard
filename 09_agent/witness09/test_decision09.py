"""No project-specific coordinates or private data required."""
from copy import deepcopy
import pytest

import anchors
import decision
from inspector import inspect
from bench import remove, serial, parse_pair
from smoke import fixture


def basic():
    d=parse_pair(fixture())
    d["sch"].find(".//part[@name='R2']").set("deviceset","GEN")
    sets=d["sch"].find(".//devicesets")
    sets.remove(sets.findall("deviceset")[1])
    return d


def test_generic_requires_both_drawings_and_correct_nets():
    d=basic()
    assert not anchors.candidates(d)
    remove(d,"R2")
    found=anchors.candidates(d)
    assert len(found)==1
    (key,)=found
    assert key[:4]==("R",(30,30),(15,30),("SDA","VCC"))
    d["brd"].find(".//signal[@name='VCC']/wire[2]").set("layer","16")
    assert not anchors.candidates(d)


def test_ambiguous_anchors_never_choose_by_number():
    d=basic()
    remove(d,"R2")
    remove(d,"R3")
    summary,proposal=anchors.propose(d,{})
    assert summary["possible"]>=2 and not proposal


def test_provisional_peer_match_and_deformed_terminal(monkeypatch):
    doc=basic()
    remove(doc,"R2")
    before=serial(doc)
    monkeypatch.setattr(anchors,"compare",lambda *args:dict(trials=[dict(value=4700,passed=True)]))
    s,(ref,nodes)=anchors.propose(doc,anchors.features(doc))
    assert ref=="R90001" and s["value"]=="4700"
    assert serial(doc)==before
    decision.insert(doc,{ref:nodes})
    saved=serial(doc)
    assert anchors.recheck(saved,ref)
    assert not inspect(before,saved,())["blocks"]
    doc["brd"].find(".//element[@name='R90001']").set("x","15.1")
    assert not anchors.recheck(serial(doc),ref)
    assert inspect(before,serial(doc),())["blocks"]


def test_no_probe_pass_and_no_generic_feedback_replacement(monkeypatch):
    monkeypatch.setattr(anchors,"compare",lambda *args:dict(trials=[dict(value=10000,passed=False)]))
    assert not anchors.choose("R",("VCC","SDA"),{},"0603")[0]
    assert not anchors.choose("R",("A","B"),{},"0603")[0]


def test_immediate_contacts_require_exact_pin_and_gate():
    d=basic()
    # Put an existing pin exactly on R2 pin 1. Move its pinref onto the same segment.
    s=d["sch"]
    s.find(".//instance[@part='R1']").set("y","30")
    net=s.find(".//net[@name='VCC']")
    a,b=net.findall("segment")
    b.append(deepcopy(a.find("pinref")))
    net.remove(a)
    for tag in ("wire","label"):
        b.remove(b.find(tag))
    restored=serial(d)
    assert anchors.recheck(restored,"R2")
    damaged=deepcopy(d)
    remove(damaged,"R2")
    assert not inspect(serial(damaged),restored,())["blocks"]
    s.find(".//instance[@part='R1']").set("x","31")
    assert not anchors.recheck(serial(d),"R2")
    b.findall("pinref")[1].set("pin","2")
    with pytest.raises(ValueError,match="conflicting nets"):
        anchors.recheck(serial(d),"R2")
    assert inspect(serial(damaged),serial(d),())["blocks"]


@pytest.mark.parametrize("code",["blocks","concerns"])
def test_staging_rejection_and_rollback(tmp_path,monkeypatch,code):
    data=fixture()
    before=dict(data)
    decision_report={"written":False}
    def veto(*args):
        assert args[1]==before
        return {**dict(blocks=[],concerns=[]),code:["test"]}
    monkeypatch.setattr(decision,"validate",veto)
    other=tmp_path/"sibling"
    other.write_bytes(b"unchanged")
    decision.publish(tmp_path/"out",data,data,(),[],[],decision_report)
    assert not decision_report["written"] and list(tmp_path.iterdir())==[other]
    assert data==before and other.read_bytes()==b"unchanged"
    with pytest.raises(ValueError):
        decision.publish(other,data,data,(),[],[],decision_report)


def test_limits_leave_no_partial_copy(tmp_path):
    d=basic()
    d["brd"].find(".//element[@name='R3']").set("value","470")
    y=decision.review(serial(d),(),tmp_path/"out",limit=0)
    assert y["stop"]=="limit" and not y["written"] and not any(tmp_path.iterdir())
