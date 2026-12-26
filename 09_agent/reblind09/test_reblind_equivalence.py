"""Generated two-sided EAGLE fixtures, with no board archive dependency."""
from copy import deepcopy
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reblind09.equivalence import assess, equivalent


def fixture(refs=("C1", "R3")):
    sch = ET.fromstring('<eagle><drawing><schematic><libraries><library name="passives">'
        '<symbols/><devicesets/></library></libraries><parts/><sheets><sheet>'
        '<instances/><nets/></sheet></sheets></schematic></drawing></eagle>')
    brd = ET.fromstring('<eagle><drawing><board><libraries><library name="passives">'
        '<packages><package name="0603">'
        '<smd name="1" x="-0.6" y="0" dx="0.6" dy="0.8" layer="1"/>'
        '<smd name="2" x="0.6" y="0" dx="0.6" dy="0.8" layer="1"/>'
        '</package></packages></library></libraries><elements/><signals/>'
        '</board></drawing></eagle>')
    for kind in ("C","R"):
        symbol = ET.SubElement(sch.find(".//symbols"),"symbol", name=kind)
        ds = ET.SubElement(sch.find(".//devicesets"),"deviceset", name=kind,prefix=kind)
        ET.SubElement(ET.SubElement(ds,"gates"),"gate",name="G",symbol=kind)
        dev = ET.SubElement(ET.SubElement(ds,"devices"),"device",name="",package="0603")
        con = ET.SubElement(dev,"connects")
        for pin, x, rot in (("1","-2.54","R0"),("2","2.54","R180")):
            ET.SubElement(symbol,"pin",name=pin,x=x,y="0",rot=rot,direction="pas")
            ET.SubElement(con,"connect",gate="G",pin=pin,pad=pin)
    for name in ("VCC","GND"):
        n = ET.SubElement(sch.find(".//nets"),"net",name=name)
        ET.SubElement(n,"segment")
        sig = ET.SubElement(brd.find(".//signals"),"signal",name=name)
        ET.SubElement(sig,"wire",x1="1.4",x2="7",y1="7",y2="7",layer="1")
    for i,ref in enumerate(refs):
        val = "4.7K" if ref.startswith("R") else "0.1uF"
        ET.SubElement(sch.find(".//parts"),"part",name=ref,library="passives",
                      deviceset=ref[0],device="",value=val)
        ET.SubElement(sch.find(".//instances"),"instance",part=ref,x=str(5+i),y="2",gate="G")
        e = ET.SubElement(brd.find(".//elements"),"element",name=ref,x=str(2+i),y="7",
                          package="0603",library="passives",value=val,smashed="yes")
        ET.SubElement(e,"attribute",name="MPN",value="PART-"+ref)
        ET.SubElement(e,"attribute",name="NAME",x="9",y="7")
        for index, pin in enumerate(("1","2")):
            ET.SubElement(sch.findall(".//segment")[index],"pinref",part=ref,gate="G",pin=pin)
            ET.SubElement(brd.findall(".//signal")[index],"contactref",element=ref,pad=pin)
    return {"sch":sch,"brd":brd}


def raw(doc):
    return {k:ET.tostring(v) for k,v in doc.items()}


def change(doc, ref, new, turn=False):
    for root in doc.values():
        for obj in root.iter():
            key = {"part":"name", "instance":"part", "element":"name",
                   "pinref":"part","contactref":"element"}.get(obj.tag)
            if not key or obj.get(key)!=ref:
                continue
            obj.set(key,new)
            if turn and obj.tag in ("instance","element"):
                obj.set("rot","R180")
            if turn and obj.tag in ("pinref","contactref"):
                attr = "pin" if obj.tag=="pinref" else "pad"
                obj.set(attr,{"1":"2","2":"1"}[obj.get(attr)])


def test_same_value_changes_and_both_origins():
    doc=fixture()
    gold=raw(doc)
    for node in doc["sch"].findall(".//part")+doc["brd"].findall(".//element"):
        node.set("value","4K7" if node.get("name")=="R3" else "0.1UF")
    for sig in doc["brd"].findall(".//signal"):
        sig[:] = list(reversed(sig))
    assert equivalent(gold,raw(doc),["value:R3"])
    edited=deepcopy(doc)
    item=edited["brd"].find(".//element")
    item.set("x","2.0001")
    item.set("value","100nF")
    item.attrib.pop("smashed")
    item.remove(item.find("attribute[@name='NAME']"))
    assert equivalent(gold,raw(edited),["lost:C1"])
    assert not equivalent(gold,raw(edited),["open:R3.2"])
    edited["sch"].find(".//instance").set("y","2.0003")
    assert not equivalent(gold,raw(edited),["lost:C1"])


def test_temporary_name_rotation_and_missing_procurement():
    doc=fixture()
    gold=raw(doc)
    change(doc,"C1","C90001",True)
    cap=doc["brd"].find(".//element")
    cap.remove(cap.find("attribute[@name='MPN']"))
    trial=raw(doc)
    saved=deepcopy(trial)
    report=assess(gold,trial,["lost:C1","open:R3.2"])
    assert report == dict(equivalent=True,unknown=["C1:MPN"],reason="")
    assert saved == trial
    contact=doc["brd"].find(".//contactref[@element='R3']")
    contact.set("pad","2")
    assert not equivalent(gold,raw(doc),["lost:C1","open:R3.2"])


@pytest.mark.parametrize("ref", ("C90000","C10","R90001","C100000"))
def test_reject_nonprovisional_or_cross_kind_names(ref):
    doc=fixture()
    gold=raw(doc)
    change(doc,"C1",ref)
    assert not equivalent(gold,raw(doc),["lost:C1"])


@pytest.mark.parametrize("tag, path, attr, new", [
    ("brd",".//element","rot","R90"),
    ("sch",".//instance","rot","MR180"),
    ("brd",".//element","package","0805"),
    ("sch",".//part","technology","different"),
    ("sch",".//part","device","different"),
    ("brd",".//element","value","0.1nF"),
    ("brd",".//attribute","value","OTHER"),
    ("brd",".//contactref","pad","2"),
    ("sch",".//pinref","gate","BAD"),
    ("sch",".//part[@name='R3']","value","10K"),
    ("brd",".//element[@name='R3']","x","3.00001"),
    ("brd",".//wire","x2","7.00001"),
    ("brd",".//smd","dx","0.9"),
])
def test_electrical_identity_unselected_and_geometry(tag,path,attr,new):
    doc=fixture()
    gold=raw(doc)
    change(doc,"C1","C90002")
    doc[tag].find(path).set(attr,new)
    assert not equivalent(gold,raw(doc),["lost:C1"])


def test_rotation_requires_nonpolar_symmetric_package_and_exact_net_swap():
    doc=fixture()
    gold=raw(doc)
    doc["sch"].find(".//instance").set("rot","R180")
    doc["brd"].find(".//element").set("rot","R180")
    assert not equivalent(gold,raw(doc),["lost:C1"])
    for polar in (True,False):
        doc=fixture()
        if polar:
            doc["sch"].find(".//deviceset").set("name","CAP_POL")
            doc["sch"].find(".//part").set("deviceset","CAP_POL")
        else:
            doc["brd"].find(".//smd").set("dx","1.2")
        gold=raw(doc)
        change(doc,"C1","C90009",True)
        assert not equivalent(gold,raw(doc),["lost:C1"])


def test_two_rebuilt_parts_and_ambiguous_correspondence():
    for ambiguous in (False,True):
        doc=fixture(("C1","C2"))
        if ambiguous:
            for d,kind in (("brd","element"),("sch","instance")):
                a,b=doc[d].findall(".//"+kind)
                b.set("x",a.get("x"))
        gold=raw(doc)
        change(doc,"C1","C90004",True)
        change(doc,"C2","C90003")
        assert equivalent(gold,raw(doc),["lost:C1","lost:C2"]) != ambiguous


def test_unsupported_input_or_partial_repair():
    doc=fixture()
    gold=raw(doc)
    assert not equivalent(gold,{"brd":b"not a pair"},["lost:C1"])
    assert not equivalent(gold,gold,["lost:C99"])
    change(doc,"C1","C90001",True)
    assert not equivalent(gold,raw(doc),[])
    doc["brd"].find(".//element[@name='R3']").set("value","22K")
    assert not equivalent(gold,raw(doc),["lost:C1","common:R3"])


def test_wrong_explicit_value_attribute_and_unknown_pad_are_not_equivalent():
    doc=fixture()
    gold=raw(doc)
    assert not equivalent(gold,gold,["open:R3.999"])
    assert not equivalent(gold,gold,["value:R9"])
    ET.SubElement(doc["brd"].find(".//element"),"attribute",name="VALUE",value="0.1nF")
    assert not equivalent(gold,raw(doc),["lost:C1"])


def test_technology_units_and_voltage_suffix_are_never_removed():
    doc=fixture()
    gold=raw(doc)
    for obj in (doc["sch"].find(".//part"),doc["brd"].find(".//element")):
        obj.set("value","100nF/10V")
    assert not equivalent(gold,raw(doc),["lost:C1"])
    for obj in (doc["sch"].find(".//part"),doc["brd"].find(".//element")):
        obj.set("value","0.0000001F")
    assert equivalent(gold,raw(doc),["lost:C1"])
