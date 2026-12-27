"""Synthetic board pairs only. Do not import any blind data."""
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import gap_release as gap
from oneside09.test_landing_single import _indicator, _others, _removed, raw
from reblind09.equivalence import equivalent


def reference():
    doc = _indicator()
    sch,brd = doc["sch"],doc["brd"]
    symbols=sch.find(".//symbols")
    symbols.remove(symbols.find("symbol[@name='C']"))
    for tree in doc.values():
        for node in tree.iter():
            for k in ("deviceset","symbol","pin","name","package","prefix","part","element"):
                if node.get(k) in ("R","R1","LED","K","A"):
                    node.set(k,{"R":"C","R1":"C1","LED":"ATMEGA328","K":"AREF","A":"GND"}[node.get(k)])
    for el in (sch.find(".//part"),brd.find(".//element")):
        el.set("value","100n")
    for tree,tag in ((sch,"net"),(brd,"signal")):
        source=tree.find(".//"+tag+"[@name='+5V']")
        target=tree.find(".//"+tag+"[@name='GND']")
        for edge in list(source):
            if edge.tag in ("contactref","segment"):
                source.remove(edge)
                target.append(edge)
    remote=brd.find(".//signal[@name='+5V']")
    remote.remove(remote.find("wire"))
    for vertex in brd.findall(".//polygon/vertex"):
        if vertex.get("x")=="6":
            vertex.set("x","3.08")
    return doc


def test_reference_window_and_unselected_objects(tmp_path):
    doc=reference()
    original=raw(doc)
    assert gap.propose(original,{})[0] is None
    from field09.blind import _delete
    _delete(doc,"C1")
    before=raw(doc)
    copy,info=gap.propose(before,{})
    assert copy and not info["unique"] and info["returnOutline"]
    assert info["q"]==100000 and info["reason"]=="ADC reference"
    assert equivalent(original,copy,["lost:C1"])
    saved=gap.gate.snapshot(tmp_path/"proposal",copy)
    ops=["lost:"+info["ref"]]
    assert gap.valid(before,saved,ops)
    brd=ET.fromstring(saved["brd"])
    brd.find(".//element[@name='U1']").set("x","4")
    assert not gap.valid(before,dict(saved,brd=ET.tostring(brd)),ops)
    assert raw(doc)==before


@pytest.mark.parametrize("issue",["via","boundary","collision","conflicting plane"])
def test_bad_windows_never_authorize(issue):
    doc=reference()
    from field09.blind import _delete
    _delete(doc,"C1")
    signal=doc["brd"].find(".//signal")
    if issue=="via":
        ET.SubElement(signal,"via",x="2.6",y="7",drill="0.3")
    elif issue=="boundary":
        for v in doc["brd"].findall(".//polygon/vertex"):
            if v.get("x")=="3.08":
                v.set("x","2.7")
    elif issue=="collision":
        ET.SubElement(signal,"wire",x1="2.55",y1="7",x2="2.7",y2="7",layer="1")
    else:
        ET.SubElement(signal,"polygon",layer="1")
    assert gap.propose(raw(doc),{})[0] is None


def test_role_requires_single_isolated_regulator():
    pins=[("VCAP","core"),("VSS","GND")]
    facts={"devices":[("PIC32MX270F256B","",pins)]}
    role,=gap._roles(facts,{})
    assert role[-1]==10000000
    pins.append(("VDD","core"))
    assert not list(gap._roles(facts,{}))
    pins.pop()
    assert not list(gap._roles(facts,{"C4":{"pads":{"1":("core",["core"])}}}))


def test_previous_combined_inverse_preserved():
    doc=_others(_indicator())
    _removed(doc)
    sig=doc["brd"].find(".//signal[@name='extraVCC']")
    sig.remove(sig.find("contactref[@element='R2']"))
    damaged=raw(doc)
    prefix=gap.gate.assemble(doc,{"open:R2.1":"extraVCC"},None)
    copy,info=gap.propose(prefix,{})
    assert gap.valid(damaged,copy,["open:R2.1","lost:"+info["ref"]])
    assert not gap.valid(damaged,copy,["lost:"+info["ref"]])
