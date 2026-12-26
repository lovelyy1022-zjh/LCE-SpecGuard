import runpy
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest
from equivalence import equivalent, parse_pair, serial

fixture = runpy.run_path(str(Path(__file__).resolve().parents[1]/"function09"/"smoke.py"))["fixture"]


def renamed():
    return {k:v.replace(b'"R2"', b'"R90001"').replace(b'"4.7k"', b'"4700"')
            for k,v in fixture().items()}


def test_loose_and_strict_value_bijection():
    original = fixture()
    assert equivalent(original, original)
    assert equivalent(original, renamed())
    assert not equivalent(original, {k:v.replace(b"R90001", b"R3") for k,v in renamed().items()})
    assert not equivalent(original, {k:v.replace(b"R90001", b"C90001") for k,v in renamed().items()})
    assert not equivalent(original, {"sch":original["sch"], "brd":renamed()["brd"]})
    assert not equivalent(original, {"sch":b"<broken", "brd":renamed()["brd"]})


def test_contact_order_and_display():
    doc = parse_pair(renamed())
    a = doc["brd"].find(".//element[@name='R90001']")
    ET.SubElement(a,"attribute",name="NAME",x="10",y="20")
    sig = doc["brd"].find(".//signal")
    sig[:] = list(reversed(sig))
    w = sig.find("wire")
    x1,x2 = w.get("x1"),w.get("x2")
    w.set("x1",x2)
    w.set("x2",x1)
    assert equivalent(fixture(), serial(doc))
    ET.SubElement(a,"attribute",name="OTHER",value="123")
    assert not equivalent(fixture(), serial(doc))


def test_reverse_passive_requires_matching_connections():
    doc = parse_pair(renamed())
    doc["brd"].find(".//element[@name='R90001']").set("rot","R180")
    assert not equivalent(fixture(), serial(doc))
    doc["sch"].find(".//instance[@part='R90001']").set("rot","R180")
    for ext,xpath,field in (("sch",".//pinref[@part='R90001']","pin"),
                            ("brd",".//contactref[@element='R90001']","pad")):
        for x in doc[ext].findall(xpath):
            x.set(field, str(3-int(x.get(field))))
    assert equivalent(fixture(), serial(doc))


@pytest.mark.parametrize("ext,path,key,value",[
    ("sch",".//part[@name='R90001']","value","470"),
    ("brd",".//element[@name='R90001']","value","470"),
    ("brd",".//element[@name='R90001']","x","17"),
    ("brd",".//element[@name='R90001']","package","0805"),
    ("sch",".//instance[@part='R90001']","y","40"),
    ("sch",".//pinref[@part='R90001']","pin","3"),
    ("brd",".//contactref[@element='R90001']","pad","3"),
    ("brd",".//signal/wire","width","0.4"),
    ("brd",".//element[@name='R3']","x","99"),
    ("sch",".//part[@name='R1']","value","330"),
])
def test_no_residual_or_collateral_changes(ext,path,key,value):
    doc = parse_pair(renamed())
    doc[ext].find(path).set(key,value)
    assert not equivalent(fixture(), serial(doc))
