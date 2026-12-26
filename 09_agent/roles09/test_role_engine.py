"""Synthetic fault pairs, partial recovery and opt-in replay of the public ledger."""
from pathlib import Path
from copy import deepcopy
import json
import sys
from unittest.mock import patch
import pytest

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import role_driver
import branch_gate as gate
import role_engine as engine
import role_score
from preview_check import retained_sites, partial_reference
from reblind09.test_reblind_equivalence import fixture,raw
from reblind09.equivalence import equivalent
from role_inputs import read,b
from geo_rebuild import quantity
from secondary import review


def mixed():
    doc=fixture()
    doc["brd"].find(".//element").set("value","10pF")
    actions={"value:C1":"0.1uF","common:R3":"1000"}
    proofs={"value:C1":{"direct":True},"common:R3":{"complete":True,"feasible":True}}
    return doc,actions,proofs


def test_rollback_retains_other_site(tmp_path):
    doc,changes,proof=mixed()
    original=raw(doc)
    output,checks,kept,audit=gate.apply_batch(original,doc,changes,None,proof,tmp_path/"case")
    assert raw(doc)==original and kept==["value:C1"] and audit["ok"]
    assert [x["rolledBack"] for x in checks]==[False,True]
    assert output==read(tmp_path/"case"/"rollback-1")==read(tmp_path/"case"/"retained")
    assert equivalent(raw(fixture()),output,["value:C1"])


def test_late_rollback_and_readback(tmp_path):
    doc,changes,proof=mixed()
    proof["common:R3"]["outlier"]=True
    initial=raw(doc)
    _,checks,kept,_=gate.apply_batch(initial,doc,changes,None,proof,tmp_path/"stage")
    assert len(kept)==2
    clean=gate.withdraw(doc,initial,changes,None,checks,{"R3"},tmp_path/"rollback")
    assert clean==["value:C1"] and checks[1]["rolledBack"]
    assert equivalent(raw(fixture()),read(tmp_path/"rollback"),clean)


def test_unselected_tamper_and_empty_retention(tmp_path):
    doc,_,proof=mixed()
    initial=raw(doc)
    def corrupt(*args):
        other=deepcopy(doc)
        other["brd"].find(".//element").set("value","0.1uF")
        other["sch"].find(".//part[@name='R3']").set("value","1")
        return raw(other)
    with patch.object(gate,"assemble",corrupt):
        output,checks,kept,_=gate.apply_batch(initial,doc,{"value:C1":"0.1uF"},None,
                                                proof,tmp_path/"tamper")
    assert output==initial and not kept and checks[0]["rolledBack"]
    assert not (tmp_path/"tamper"/"retained").exists()


def test_independent_partial_score():
    gold=fixture()
    bad=deepcopy(gold)
    bad["brd"].find(".//element").set("value","10pF")
    b._delete(bad,"R3")
    target=partial_reference(raw(gold),raw(bad),["lost:R3"])
    b._delete(gold,"R3")
    assert equivalent(raw(gold),target,["value:C1"])
    assert retained_sites(["lost:R3"],["lost:R90001"])=={"lost:R3"}
    assert not retained_sites(["lost:R3"],["lost:C90001"])


def test_template_free_functional_estimate(tmp_path):
    p=dict(kind="C",pkg="0402",sch="",pcb="",library="",
           pads={"1":("3V3",["3V3"]),"2":("GND",["GND"])})
    g=dict(role="decoupling",preferred=100000,basis="device_function")
    other=[(100000,"decoupling","pin","first"),(1000000,"bulk","weak","other")]
    with patch.object(engine.role_spice,"evaluate",return_value={"grounded":False}):
        candidate=engine.nominate("C1",p,{},None,[],g,other,{"devices":[]},tmp_path)
    info,_,votes,_,_,possible,q,src,_,obs=candidate
    assert q==100000 and src=="functional synthesis" and not obs
    proof=engine.authority(info,q,votes,g,src,None,possible,obs,False)
    assert proof["function"] and gate.evidence("lost:C1",proof)==""
    assert not proof["hardCorrection"]


def test_no_solo_model_authorization():
    hint={"role":"regulator_output"}
    proof=engine.authority(hint,10000000,{10000000:{"estimate":3,"first":3}},
        dict(low=1000000,high=22000000,basis="device_function"),
        "model",100000,{100000,10000000},[],True)
    assert gate.evidence("common:C1",proof)
    assert gate.evidence("lost:R1",{"feasible":True,"paired":True,"complete":False})
    assert gate.evidence("common:C1",{"feasible":False,"fixed":True,"complete":True})


def test_frozen_public_ledger():
    path=HERE/"report.json"
    if not path.exists():
        pytest.skip("pending the sealed trial")
    data=json.loads(path.read_bytes())
    assert data["revision"]["code"]==role_driver.stamp()
    for name,digest in data["repair"].items():
        assert role_driver.sha((HERE/name).read_bytes().replace(b"\r\n",b"\n"))==digest
    role_score.verify_report(data)
    review(data)
    data["rows"][0]["bill"]="42"
    with pytest.raises(ValueError):
        role_score.verify_report(data)


def test_no_instance_paired_reconstruction(tmp_path):
    """One embedded library, no placed instances. Hypothetical model outputs."""
    from xml.etree import ElementTree as ET
    doc=fixture(("C1",))
    sets=doc["sch"].find(".//devicesets")
    sets.remove(sets.find("deviceset[@name='R']"))
    for i,seg in enumerate(doc["sch"].findall(".//segment")):
     ET.SubElement(seg,"wire",x1=("2.46","7.54")[i],y1="2",x2=str(i*10),y2="2",layer="91")
    doc["brd"].findall(".//signal/wire")[1].set("x1","2.6")
    for tag in ("net","signal"):
     for tree in doc.values():
      for el in tree.findall(".//"+tag+"[@name='VCC']"):el.set("name","3V3")
    gold=raw(doc)
    b._delete(doc,"C1")
    assert not doc["sch"].findall(".//part") and not doc["brd"].findall(".//element")
    damaged=raw(doc)
    first=dict(alerts=[],rules=[dict(refs=[],role="unknown",unit="pF",min=0,max=0)])
    ctx=engine.base.context(damaged,first)
    assert not ctx[1] and ctx[3]["strong"]==1
    ref=next(iter(ctx[-1]))
    guess=dict(estimates=[dict(ref=ref,role="decoupling",low=10000,preferred=100000,high=1000000,basis="device_function")])
    other=dict(rows=[dict(ref=ref,first=dict(role="decoupling",value=100000,basis="pin"),other=dict(role="bulk",value=1000000,basis="weak"))])
    test=tmp_path
    with patch.object(engine.role_spice,"evaluate",return_value={"grounded":False}):
     out=engine.stage(damaged,first,guess,other,{"alerts":[]},test/"candidate",test/"cache",ctx)
    assert out["candidate"] and out["trials"][0]["source"]=="functional synthesis"
    assert equivalent(gold,read(test/"candidate"),["lost:C1"])


def test_posthoc_diagnostics():
    from post_guard import holes
    assert holes({"R1","R3","R4","C1","C2"})=={"R":"R2"}
    assert holes({"R1","R4","C3","C5"})=={}
    report=json.loads((HERE/"report.json").read_bytes())
    def item(name):
        data=json.loads((HERE/name).read_bytes())
        assert data["seal"]==report["seal"]
        return data
    exposure=item("exposure.json")
    for name,stats in [("examples",exposure["totals"]),("control",exposure["totals"]["control"])]:
        sims=[s for b in exposure["boards"].values() for s in b[name]]
        assert stats["complete"]==sum(s["complete"] for s in sims)
        assert stats["bounded"]==sum(s["complete"] and s["constrained"] for s in sims)
    parts=item("previews.json")
    flagged=item("residual_flags.json")
    main=[r for r in report["rows"] if r["group"]=="main"]
    assert {r["id"] for r in main if r["preview"]}=={r["id"] for r in parts["items"]}
    assert {r["id"] for r in main if r["final"]["written"]}=={r["id"] for r in flagged["rows"]}
    assert parts["counts"]["afterRollbackEquivalent"]==sum(
        r["equivalent"] and r["rolledBack"] for r in parts["items"])
    for stats in flagged["stats"]:
        match=[r for r in flagged["rows"] if any(c["level"]>=stats["level"] for c in r["clues"])]
        assert stats["flagged"]==len(match) and stats["bad"]==sum(not r["equivalent"] for r in match)
