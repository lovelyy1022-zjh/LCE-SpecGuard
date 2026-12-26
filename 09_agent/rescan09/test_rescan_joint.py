"""Isolated C reconstruction, competing hypotheses and independent veto regressions."""
from pathlib import Path
import sys
from unittest.mock import patch
from xml.etree import ElementTree as ET
import pytest

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import joint_scan as j
from scan_inputs import read,b
from reblind09.test_reblind_equivalence import fixture,raw
from reblind09.equivalence import equivalent


def pair():
    doc=fixture(("C1",))
    sets=doc["sch"].find(".//devicesets")
    sets.remove(sets.find("deviceset[@name='R']"))
    for i,seg in enumerate(doc["sch"].findall(".//segment")):
        ET.SubElement(seg,"wire",x1=("2.46","7.54")[i],y1="2",x2=str(i*10),y2="2",layer="91")
    doc["brd"].findall(".//signal/wire")[1].set("x1","2.6")
    for tag in ("net","signal"):
        for tree in doc.values():
            for el in tree.findall(".//"+tag+"[@name='VCC']"):
                el.set("name","3V3")
    original=raw(doc)
    b._delete(doc,"C1")
    return original,raw(doc)


def repair(tmp_path, uncertain=False):
    original,data=pair()
    first=dict(alerts=[],rules=[dict(refs=[],role="unknown",unit="pF",min=0,max=0)])
    ctx=j.old.base.context(data,first)
    assert not ctx[1]
    ref=next(iter(ctx[-1]))
    guess=dict(estimates=[dict(ref=ref,role="decoupling",low=10000,preferred=100000,
                               high=1000000,basis="device_function")])
    alt=dict(rows=[dict(ref=ref,first=dict(role="decoupling",value=100000,basis="pin"),
                        other=dict(role="bulk",value=1000000,basis="weak"))])
    with patch.object(j.old.role_spice,"evaluate",return_value={"grounded":False}):
        status=j.stage(data, first, guess, alt, None if uncertain else {"alerts":[]},
                       tmp_path/"candidate",tmp_path/"cache",ctx)
    return status,original


def test_no_instance(tmp_path):
    result,gold=repair(tmp_path)
    assert result["joint"]["orphan"] and result["candidate"]
    assert not result["inspections"]["after"]
    assert equivalent(gold,read(tmp_path/"candidate"),["lost:C1"])


def test_missing_review_veto(tmp_path):
    status,_=repair(tmp_path,True)
    assert not status["candidate"] and not (tmp_path/"candidate").exists()


def test_recheck_independent(tmp_path):
    with patch.object(j.remnant,"scan",return_value=[dict(ref="",alarm=False,block=True,slot=None)]):
        status,_=repair(tmp_path)
    assert not status["candidate"] and not (tmp_path/"candidate").exists()


def test_conditioning():
    p=dict(sch="4700",pcb="4",pads={"1":("A",[]),"2":("B",["B"])})
    before={"R1":p,"R2":p}
    result=j.conditioned(before,{"value:R1":"4700","open:R1.1":"A"},{"R2"})
    assert list(result)==["R1"] and result["R1"]["pcb"]=="4700"
    assert result["R1"]["pads"]["1"][1]==["A"] and p["pads"]["1"][1]==[]


def decision(val="26.7k",ds="16.2KOHM1/10W1%(0603)",primary=False,probe=True):
    p=dict(sch=val,pcb=val,kind="R",library=ds,pkg="0603",pads={"1":("A",["A"]),"2":("B",["B"])})
    return j.crosscheck.shared("R1",p,{},None,{16200:{"fixed":14}},16200,
                               {16200},[],"divider",primary,probe,False)


def test_library_reuse_and_single_vote():
    assert not decision()["alarm"]
    assert not decision(ds="R")["alarm"]
    assert not decision("16.2k",primary=True)["replace"]
    assert decision("0.1k",primary=True)["replace"]


def test_ambiguous_layout():
    _,data=pair()
    opts=j.remnant.slots(j.analyze(data)[2])
    assert opts
    other=dict(opts[0],t=(40,50))
    assert j.geometry([],opts+[other],{})==([],False)


def test_unmatched_label_cannot_authorize_an_edit():
    _,pair_data=pair()
    options=j.remnant.slots(j.analyze(pair_data)[2])
    raw_alert={"alerts":[dict(kind="lost",ref="C?",pad="")]}
    assert j.bind(raw_alert,options)["alerts"][0]["ref"]==options[0]["ref"]
    assert raw_alert["alerts"][0]["ref"]=="C?"
    assert j.bind(raw_alert,[]) is raw_alert
    assert j.bind(raw_alert,options+[dict(options[0],t=(1,2))]) is raw_alert
    unrelated={"alerts":[dict(kind="lost",ref="R?",pad="")]}
    assert j.bind(unrelated,options) is unrelated


def test_point_to_point_contact_needs_independent_coordinate_and_gate():
    doc=fixture()
    owner=doc["sch"].find(".//instance[@part='C1']")
    anchor=doc["sch"].find(".//instance[@part='R3']")
    pin=doc["sch"].find(".//symbol[@name='C']/pin[@name='1']")
    segment=doc["sch"].find(".//segment")
    anchor.set("x",owner.attrib["x"])
    j.direct_contact(doc,segment,"C1",owner,pin)
    anchor.set("x","5.002")
    with pytest.raises(ValueError):
        j.direct_contact(doc,segment,"C1",owner,pin)
    anchor.set("x",owner.attrib["x"])
    anchor.set("gate","OTHER")
    with pytest.raises(ValueError):
        j.direct_contact(doc,segment,"C1",owner,pin)


def test_joint_conflict_does_not_promote_any_subset():
    axes={"open:R1.1":"GND","value:C1":"12pF"}
    def partial(doc,data,edits,add,proof,answer):
        return (None,"conflict") if len(edits)==2 and add else (data,"consistent")
    with patch.object(j,"compatible",side_effect=partial):
        pick,paths=j.search(None,{"sch":b"test"},axes,[{"ref":"R2"}],{}, {})
    assert not pick and len(paths)==8
    assert sum(p["note"]=="partial only" for p in paths)==6


def test_single_weak_device_hint_is_not_authority():
    assert not decision("0.1k",primary=False,probe=False)["replace"]
