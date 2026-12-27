"""Offline arbitration and component acceptance on generated EAGLE documents."""
from copy import deepcopy
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import device_panel as panel
from reblind09.test_reblind_equivalence import fixture, raw


def open_pair(shared=False):
    doc=fixture()
    if shared:
        doc["sch"].find(".//net").set("name","SENSE")
        doc["brd"].find(".//signal").set("name","SENSE")
    after=raw(doc)
    signal=doc["brd"].find(".//signal")
    signal.remove(signal.find("contactref[@element='R3']"))
    return raw(doc),after


def proof(q=4700, unique=True, conflict=False):
    return {"R3":dict(q=q,unique=unique,conflict=conflict)}


def test_contact_edit_checks_the_original_pad_and_inventory():
    before,after=open_pair()
    action=["open:R3.1"]
    row,=panel.inspect_edits(before,after,action,{})
    assert row["ok"] and row["reason"]=="mapped contact reconnected"
    for a,b,ops in ((before,before,action),(after,after,action),
                    (before,after,["open:R3.2"]),(before,after,["open:C1.1"])):
        assert not panel.inspect_edits(a,b,ops,{})[0]["ok"]
    damaged=dict(after)
    doc=ET.fromstring(damaged["brd"])
    doc.find(".//element[@name='C1']").set("x","19")
    damaged["brd"]=ET.tostring(doc)
    assert not panel.inspect_edits(before,damaged,action,{})[0]["ok"]
    assert not panel.inspect_edits(before,after,action,proof(conflict=True))[0]["ok"]


def test_value_repair_preserves_schematic_and_requires_a_change():
    doc=fixture()
    after=raw(doc)
    doc["brd"].find(".//element[@name='R3']").set("value","47K")
    before=raw(doc)
    assert panel.inspect_edits(before,after,["value:R3"],{})[0]["ok"]
    assert not panel.inspect_edits(after,after,["value:R3"],{})[0]["ok"]
    doc["sch"].find(".//part[@name='R3']").set("value","47K")
    both=raw(doc)
    assert not panel.inspect_edits(both,after,["value:R3"],{})[0]["ok"]
    row,=panel.inspect_edits(both,after,["common:R3"],proof())
    assert row["ok"] and row["reason"]=="independent nominal"
    row,=panel.inspect_edits(both,after,["common:R3"],{})
    assert row["ok"] and row["reason"]=="prior nominal requires review"


def objection(site, **evidence):
    return dict(site=site,cleared=False,evidence=evidence)


def arbitrate(items, proofs=None, shared=False, skipped=0):
    before,after=open_pair(shared)
    return panel.arbitrate(before,after,["open:R3.1"],items,proofs or {},dict(skipped=skipped))


def test_unrelated_literal_can_only_clear_an_isolated_parse_objection():
    notes=[objection("check:C1"),objection("common:C1"),objection("open:C1.1"),
           objection("check:R3"),objection("check:C1",asymmetric=True),
           objection("check:C1",conflicts=["external"]),dict(cleared=True)]
    frozen=deepcopy(notes)
    assert [v["cleared"] for v in arbitrate(notes)]==[True,False,False,False,False,False]
    assert notes==frozen
    assert not arbitrate(notes[:1],shared=True)[0]["cleared"]


@pytest.mark.parametrize("evidence,ok",[(proof(),True),(proof(47000),False),
    (proof(unique=False),False),(proof(conflict=True),False),({},False)])
def test_objection_needs_exact_nonconflicting_current_nominal(evidence,ok):
    result=arbitrate([objection("common:R3"),objection("common:C1")],evidence)
    assert [v["cleared"] for v in result]==[ok,False]


def test_operating_dispute_needs_untouched_isolated_branch_and_complete_measurement():
    notes=[objection("uncertain:limits",operating=True,unresolved=[r])
           for r in ("C1","R3","C999")]
    assert [v["cleared"] for v in arbitrate(notes)]==[True,False,False]
    assert not arbitrate(notes[:1],shared=True)[0]["cleared"]
    assert not arbitrate(notes[:1],skipped=1)[0]["cleared"]
    assert not arbitrate([objection("uncertain:limits",unresolved=["C1"])])[0]["cleared"]


@pytest.fixture
def snapshots(monkeypatch):
    # Substitute the storage boundary only. Exercise both real XML inverse checks.
    writes={}
    def snapshot(path,data):
        assert path.name not in writes
        writes[path.name]=deepcopy(data)
        return writes[path.name]
    monkeypatch.setattr(panel.gate,"snapshot",snapshot)
    return writes


def marked_board():
    doc=fixture()
    for area,tag in (("sch","part"),("brd","element")):
        node=doc[area].find(".//"+tag+"[@name='R3']")
        for old in node.findall("attribute[@name='MPN']"):
            node.remove(old)
        ET.SubElement(node,"attribute",name="MPN",value="RC0603FR-0710KL")
        ET.SubElement(node,"attribute",name="MF",value="Yageo")
    return raw(doc)


def test_repair_rechecks_manufacturer_markings_after_the_edit(snapshots):
    data=marked_board()
    prior=dict(wide={},trials=[])
    proofs=panel.evidence(data,prior)
    assert panel.conflicts(proofs)=={"common:R3"}
    original=deepcopy((data,proofs))
    saved,ops,new,steps,stops=panel.repair(data,data,[],prior,Path("memory"),proofs)
    assert not stops and ops==["common:R3"] and steps[0]["accepted"]
    assert saved==snapshots["nominal-00"] and (data,proofs)==original
    before,after=(panel.analyze(src)[1] for src in (data,saved))
    assert before["C1"]==after["C1"] and panel.dl.value(after["R3"])==10000
    assert panel.certified(new["R3"],after["R3"])
    assert panel.inspect_edits(data,saved,ops,new)[0]["ok"]


@pytest.mark.parametrize("issue",["new-conflict","wrong-value","no-proof","unselected","residual"])
def test_failed_repair_rolls_back_every_proposed_change(issue,monkeypatch,snapshots):
    data=marked_board()
    prior=dict(wide={},trials=[])
    proofs=panel.evidence(data,prior)
    if issue=="unselected":
        assemble=panel.gate.assemble
        def drift(doc,changes,added):
            result=assemble(doc,changes,added)
            board=ET.fromstring(result["brd"])
            board.find(".//element[@name='C1']").set("y","77")
            result["brd"]=ET.tostring(board)
            return result
        monkeypatch.setattr(panel.gate,"assemble",drift)
    elif issue=="residual":
        monkeypatch.setattr(panel,"unresolved",lambda x:(
            {"value:C1"} if x!=data else set(),False,[]))
    else:
        answer={"new-conflict":dict(proof(10000),C1=dict(unique=True,conflict=True,q=120000)),
                "wrong-value":proof(47000),"no-proof":{}}[issue]
        monkeypatch.setattr(panel,"evidence",lambda *_:answer)
    saved,ops,new,steps,stops=panel.repair(data,data,[],prior,Path("memory"),proofs)
    assert saved==data==snapshots["rollback-00"] and snapshots["nominal-00"]!=saved
    assert not ops and new==proofs and not steps[0]["accepted"]
    assert "nominal inverse failed" in stops and "unresolved nominal conflict" in stops


def test_unresolved_connection_or_existing_contact_edit_cannot_be_overwritten(snapshots):
    before,after=open_pair()
    conflict=proof(10000,conflict=True)
    for state,ops,reason in [(before,[],"rating or connection unresolved"),
                             (after,["open:R3.1"],"other change on same component")]:
        saved,actions,_,steps,stops=panel.repair(before,state,ops,{},Path("memory"),conflict)
        assert reason in stops and not steps and saved==state and actions==ops
    assert not snapshots
