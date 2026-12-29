"""Synthetic missing part, ambiguous geometry and previously published historical checks."""
from pathlib import Path
import json
import sys
from xml.etree import ElementTree as ET

import pytest

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import new_geometry as geom
from trial_inputs import analyze,read
from test_gap_release import reference,raw
from field09.blind import _delete


def example():
    doc=reference()
    _delete(doc,"C1")
    n=doc["brd"].find(".//signal[@name='GND']")
    n.remove(n.find("polygon"))
    ET.SubElement(n,"wire",x1="2.6",x2="4.1",y1="7",y2="7",layer="1")
    for tree in doc.values():
        for v in tree.iter():
            if v.get("name")=="up":
                v.set("name","3V3")
    return doc


def test_uninstalled_package():
    before=raw(example())
    candidate,info=geom.propose(before)
    assert info["materialized"] and not info["prescribed"] and info["alternatives"]==3
    assert info["orientations"]==2 and info["ref"]=="C1"
    assert geom.verified(before,candidate)
    part=analyze(candidate)[1]["C1"]
    assert geom.dl.joined(part) and geom.dl.wires(part)=={"3V3","GND"}
    tree=ET.fromstring(candidate["brd"])
    tree.find(".//element[@name='U1']").set("x","3")
    assert not geom.verified(before,dict(candidate,brd=ET.tostring(tree)))


@pytest.mark.parametrize("issue",["pitch","trace","mapping","missing","gap"])
def test_unsupported(issue):
    doc=example()
    pcb=doc["brd"]
    if issue=="pitch":
        pcb.find(".//smd").set("x","-0.75")
    if issue=="trace":
        pcb.find(".//signal[@name='GND']/wire").set("x1","2.55")
    if issue=="mapping":
        doc["sch"].find(".//connect").set("pad","9999")
    if issue=="missing":
        pcb.find(".//package").remove(pcb.find(".//smd"))
    if issue=="gap":
        doc["sch"].find(".//wire").set("x1","2.2")
    assert geom.propose(raw(doc))[0] is None


def test_two_independent_loci():
    doc=example()
    for net,a,b in (("GND","12.6","14.1"),("3V3","11.4","10")):
        n=doc["brd"].find(f".//signal[@name='{net}']")
        ET.SubElement(n,"wire",x1=a,x2=b,y1="7",y2="7",layer="1")
    pair,info=geom.propose(raw(doc))
    assert not pair and info["candidates"]>1
