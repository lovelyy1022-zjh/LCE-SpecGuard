"""Independent readback checks using generated EAGLE XML only."""
from copy import deepcopy
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from inverse09.attest import check_pair
from reblind09.test_reblind_equivalence import fixture, raw


def test_mixed_authorized_and_drift():
    doc = fixture()
    c = doc["brd"].find(".//contactref")
    doc["brd"].find(".//signal").remove(c)
    doc["brd"].find(".//element").set("value", "10pF")
    old = raw(doc)
    doc["brd"].find(".//signal").insert(0, c)
    doc["brd"].find(".//element").set("value", "100nF")
    changes = {"open:C1.1":"VCC", "value:C1":"100nF", "common:R3":None}
    for root in doc.values():
        ET.indent(root)
    assert check_pair(old, raw(doc), changes, None)["ok"]
    assert not check_pair(old, raw(doc), dict(changes, **{"open:C1.1":"GND"}), None)["ok"]
    assert not check_pair(old, raw(doc), {"value:C1":"100nF"}, None)["ok"]
    doc["sch"].find(".//part[@name='R3']").set("value", "100")
    assert not check_pair(old, raw(doc), changes, None)["ok"]


@pytest.mark.parametrize("ref,ds,right,wrong", [
    ("C1","0.1UF_0603","100nF","1uF"), ("C1","4.7uF","4700nF","470nF"),
    ("R3","100OHM","100R","10K"), ("R3","10KOHM","10000","10")])
def test_immutable_fixed_marking(ref, ds, right, wrong):
    doc = fixture()
    p = doc["sch"].find(f".//part[@name='{ref}']")
    e = doc["brd"].find(f".//element[@name='{ref}']")
    doc["sch"].find(f".//deviceset[@name='{ref[0]}']").set("name", ds)
    p.set("deviceset", ds)
    old = raw(doc)
    for target in (wrong, right):
        p.set("value", target)
        e.set("value", target)
        assert check_pair(old, raw(doc), {"common:"+ref:target}, None)["ok"] == (target == right)


def rebuild():
    doc = fixture()
    e = doc["brd"].find(".//element")
    for child in list(e):
        e.remove(child)
    e.attrib.pop("smashed")
    for i, seg in enumerate(doc["sch"].findall(".//segment")):
        ET.SubElement(seg, "wire", x1=("2.46","7.54")[i], y1="2", x2="0", y2="1")
    doc["brd"].findall(".//signal/wire")[1].set("x1","2.6")
    old = deepcopy(doc)
    for root in old.values():
        for parent in root.iter():
            for node in list(parent):
                if "C1" in node.attrib.values():
                    parent.remove(node)
    return raw(old), doc


@pytest.mark.parametrize("ext,path,key,val", [
    ("sch",".//instance","x","666"), ("sch",".//pinref","pin","2"),
    ("brd",".//element","rot","MR0"), ("brd",".//element","package","unknown"),
    ("brd",".//element","value","1uF"), ("brd",".//contactref","pad","2"),
    ("brd",".//wire","x2","8"), ("brd",".//smd","dx","6"),
    ("sch",".//instance","unknown","1")])
def test_rebuild(ext, path, key, val):
    before, doc = rebuild()
    assert check_pair(before, raw(doc), {}, "C1")["ok"]
    doc[ext].find(path).set(key,val)
    assert not check_pair(before, raw(doc), {}, "C1")["ok"]


def test_fail_closed():
    before, doc = rebuild()
    ET.SubElement(doc["brd"].find(".//element"),"attribute",name="MPN",value="fake")
    assert not check_pair(before, raw(doc), {}, "C1")["ok"]
    assert not check_pair(before, {"brd":b"x","sch":b"y"}, {}, None)["ok"]
    assert not check_pair(before, before, {"open:R3.2":"GND"}, None)["ok"]
    assert check_pair(before, before, {}, None)["ok"]
