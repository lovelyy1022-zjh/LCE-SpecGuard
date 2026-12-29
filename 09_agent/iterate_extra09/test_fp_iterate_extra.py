"""Synthetic geometry controls only. Never read a study archive."""
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from iterate_extra09.footprint import chip, compatible


def pair(kind="R", ds="RES-0603", device="", pkg="RES-0603", pitch=1.7):
    sch = ET.fromstring(f"""<eagle><drawing><schematic>
      <libraries><library name="a" urn="U">
      <symbols><symbol name="S"><pin name="1" direction="pas"/><pin name="2" direction="pas"/></symbol></symbols>
      <devicesets><deviceset prefix="{kind}" name="{ds}">
      <gates><gate name="g" symbol="S"/></gates><devices><device name="{device}" package="{pkg}">
      <connects><connect gate="g" pin="1" pad="1"/><connect gate="g" pin="2" pad="2"/></connects>
      </device></devices></deviceset></devicesets></library></libraries>
      <parts><part name="{kind}1" library="a" library_urn="U" deviceset="{ds}" device="{device}"/></parts>
      <sheets><sheet><instances><instance part="{kind}1" gate="g" x="1" y="1"/></instances></sheet></sheets>
      </schematic></drawing></eagle>""")
    brd = ET.fromstring(f"""<eagle><drawing><board>
      <libraries><library name="a" urn="U"><packages><package name="{pkg}"/></packages></library></libraries>
      <elements><element name="{kind}1" library="a" library_urn="U" package="{pkg}"
       x="0" y="1" rot="MR270"/></elements></board></drawing></eagle>""")
    shape = brd.find(".//package")
    for number, sign in (("1", -1), ("2", 1)):
        attrs = dict(name=number, x=str(sign*pitch/2), y="0")
        if pkg == "0207/10":
            ET.SubElement(shape, "pad", **attrs, drill="0.8128", shape="octagon")
        else:
            ET.SubElement(shape, "smd", **attrs, layer="1", dx="1.1" if pitch == 1.7 else "0.9",
                          dy="1" if pitch == 1.7 else "0.9")
    return dict(sch=sch, brd=brd)


@pytest.mark.parametrize("args", [
    ("R", "RES-0603", "", "RES-0603", 1.7),
    ("C", "CAP", "0603-CAP", "0603-CAP", 1.7),
    ("C", "CAP_CERAMIC", "", "0603-MINI-CAP", 1.5),
    ("R", "RESISTOR", "0603MINI", "0603-MINI", 1.5),
])
def test_shape_and_identity(args):
    doc, ref = pair(*args), args[0]+"1"
    assert chip(doc, ref, "0603") and compatible(doc, ref, {"package": "0603"})
    assert compatible(doc, ref, {"package": args[3], "device": args[1]+args[2]})
    assert not chip(doc, ref, "0402")
    for row in ({"package": "0603 metric"}, {"package": "0805"}, {"package": "0603", "dnp": True},
                {"package": "0603", "device": "wrong"}, {"package": "0603", "conflicts": ["duplicate"]}):
        assert not compatible(doc, ref, row)


@pytest.mark.parametrize("key,tag,name,value", [
    ("brd", "smd", "x", "-0.5"), ("brd", "smd", "dy", "1.3"), ("brd", "smd", "rot", "R90"),
    ("brd", "smd", "layer", "16"), ("brd", "element", "rot", "R42"), ("brd", "smd", "dx", "nan"),
    ("brd", "library", "urn", "Z"), ("sch", "connect", "pad", "2"),
    ("sch", "pin", "direction", "pwr"), ("sch", "device", "package", "C0603"),
])
def test_veto(key, tag, name, value):
    doc = pair()
    doc[key].find(".//"+tag).set(name, value)
    assert not chip(doc, "R1", "0603")
    assert not compatible(doc, "R1", {"package": "0603"})


def test_axial_is_not_pitch_only():
    doc = pair("R", "R-EU_", "0207/10", "0207/10", 10.16)
    item = {"package": "Axial 0207,P=10.16mm"}
    assert compatible(doc, "R1", item) and not chip(doc, "R1", "0603")
    for alias in ("Through Hole,P=10.16mm", "Axial 0207,P=10mm", "Axial 0204,P=10.16mm"):
        assert not compatible(doc, "R1", {"package": alias})
    doc["brd"].find(".//pad").set("drill", "1.0")
    assert not compatible(doc, "R1", item)
