"""No source project or reference data required."""
import json
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import thru
from field09.blind import _delete
from reblind09.test_reblind_equivalence import fixture, raw
from reblind09.equivalence import equivalent


def board(kind="R", layers=("1","16"), vertical=True):
    doc=fixture((kind+"1",))
    sets=doc["sch"].find(".//devicesets")
    sets.remove(sets.find("deviceset[@name='%s']"%("R" if kind=="C" else "C")))
    for seg,x1,x2 in zip(doc["sch"].findall(".//segment"), ("2.46","7.54"),("0","10")):
        ET.SubElement(seg,"wire",x1=x1,x2=x2,y1="2",y2="2",layer="91")
    pkg=doc["brd"].find(".//package")
    pkg.set("name","axial")
    doc["sch"].find(".//device").set("package","axial")
    el=doc["brd"].find(".//element")
    el.set("package","axial")
    if vertical:
        el.set("rot","R90")
    for p,x in zip(pkg.findall("smd"), ("-2","2")):
        p.tag="pad"
        for attr in ("dx","dy","layer"):
            del p.attrib[attr]
        p.attrib.update(x=x,drill="0.8",diameter="1.6")
    for i,w in enumerate(doc["brd"].findall(".//signal/wire")):
        if vertical:
            w.attrib.update(x1="2",x2="2",y1=("5","9")[i],y2=("4","10")[i])
        else:
            w.attrib.update(y1="7",y2="7",x1=("0","4")[i],x2=("-1","5")[i])
        w.set("layer",layers[i])
    return doc


def damage(doc):
    _delete(doc,doc["sch"].find(".//part").get("name"))
    return raw(doc)


@pytest.mark.parametrize("kind,q,layers,vertical",[
    ("R",4700,("1","16"),True),("R",4700,("16","16"),False),("C",100000,("1","1"),True)])
def test_isolated_drill_reconstruction(kind,q,layers,vertical):
    doc=board(kind,layers,vertical)
    original=raw(doc)
    assert not thru.scan(original)
    data=damage(doc)
    untouched=data.copy()
    spot,=thru.scan(data)
    assert spot["kind"]==kind and spot["freeEnds"]==2
    assert spot["slot"]["tr"]==("R90" if vertical else "R0")
    assert thru.propose(data)[0] is None
    after,info=thru.propose(data,{kind:{"q":q,"supported":True}})
    assert after and info["supported"] and data==untouched
    assert equivalent(original,after,["lost:"+kind+"1"])
    assert not thru.scan(after)
    assert thru.check_pair(data,after,{},info["ref"])["ok"]
    json.dumps([spot,info],allow_nan=False)


def test_suggested_nominal_and_collateral_edit():
    data=damage(board())
    after,info=thru.propose(data,{"R1":4700})
    assert after and not info["supported"]
    doc=thru.anchors.parse_pair(after)
    ET.SubElement(doc["brd"].find(".//signal"),"via",x="8",y="9",drill="0.3")
    assert not thru.check_pair(data,raw(doc),{},info["ref"])["ok"]
    doc=thru.anchors.parse_pair(after)
    doc["brd"].find(".//element").set("rot","R180")
    assert not thru.check_pair(data,raw(doc),{},info["ref"])["ok"]


def test_damaged_pad_is_not_a_missing_part():
    doc=board()
    sig=doc["brd"].find(".//signal")
    sig.remove(sig.find("contactref"))
    assert not thru.scan(raw(doc))


@pytest.mark.parametrize("reason",["via","copper","drill","plane","polar","layer","collision"])
def test_refuse_weak_or_conflicting_evidence(reason):
    doc=board()
    sig=doc["brd"].find(".//signal")
    if reason=="via":
        ET.SubElement(sig,"via",x="2",y="5",drill="0.4")
    if reason=="copper":
        ET.SubElement(doc["brd"].findall(".//signal")[1],"wire",x1="1",x2="3",y1="5",y2="5",layer="16")
    if reason=="drill":
        doc["brd"].find(".//pad").set("drill","1.6")
    if reason=="plane":
        sig.remove(sig.find("wire"))
        ET.SubElement(sig,"polygon",layer="16")
    if reason=="polar":
        doc["sch"].find(".//deviceset").set("name","CPOL")
    if reason=="layer":
        sig.find("wire").set("layer","20")
    if reason=="collision":
        ET.SubElement(doc["brd"].find(".//board"),"plain")
        ET.SubElement(doc["brd"].find(".//plain"),"hole",x="2.3",y="5",drill="1")
    assert not thru.scan(damage(doc))


def test_reject_ambiguous_value_and_unreliable_inputs():
    data=damage(board())
    for spec in ({"R":0},{"R":True},{"R":float("inf")},{"R":4700,"R1":4700},{"C":4700}):
        assert thru.propose(data,spec)[0] is None
