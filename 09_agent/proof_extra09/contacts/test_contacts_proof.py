"""Synthetic paired XML for read-only evidence and refusal boundaries."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hold_review import witnesses


def documents(duplicate):
    pin, pad, net = ("VCC@1", "2", "VCC") if duplicate else ("VBAT", "VBAT", "VBAT")
    package = f'<packages><package name="Q"><smd name="{pad}" x="1" y="0" layer="1" dx="1" dy="1"/>' \
              '<smd name="3" x="3" y="0" layer="1" dx="1" dy="1"/></package></packages>'
    wire = f'<net name="{net}"><segment><pinref part="U9" gate="A" pin="{pin}"/></segment></net>'
    contact = f'<contactref element="U9" pad="{pad}"/>'
    schematic = f"""<eagle><schematic>
    <libraries><library name="L">{package}
    <symbols><symbol name="S"><pin name="{pin}" direction="pwr"/><pin name="OUT"/></symbol></symbols>
    <devicesets><deviceset name="DS"><gates><gate name="A" symbol="S"/></gates><devices>
    <device name="" package="Q"><technologies><technology name=""/></technologies>
    <connects><connect gate="A" pin="{pin}" pad="{pad}"/><connect gate="A" pin="OUT" pad="3"/>
    </connects></device></devices></deviceset></devicesets></library></libraries>
    <parts><part library="L" device="" name="U9" deviceset="DS"/></parts>
    <sheets><sheet><instances><instance part="U9" gate="A"/></instances>
    <nets>{wire if duplicate else ''}
    <net name="N"><segment><pinref part="U9" gate="A" pin="OUT"/></segment></net>
    </nets></sheet></sheets></schematic></eagle>"""
    board = f"""<eagle><board><libraries><library name="L">{package}</library></libraries>
    <elements><element name="U9" library="L" package="Q" x="4" y="1"/></elements>
    <signals><signal name="{net}">{contact * (2 if duplicate else 1)}</signal>
    <signal name="N"><contactref element="U9" pad="3"/></signal></signals></board></eagle>"""
    return ET.fromstring(schematic), ET.fromstring(board)


def pair(s, b):
    return {"sch": ET.tostring(s), "brd": ET.tostring(b)}


@pytest.mark.parametrize("duplicate", [False, True])
def test_binding_changes_and_no_edits(duplicate):
    s, b = documents(duplicate)
    source = pair(s, b)
    before = deepcopy(source)
    result = witnesses(source)
    assert source == before and list(result) == ["U9"]
    assert json.loads(json.dumps(result)) == result
    b.find(".//element").set("x", "7")
    assert witnesses(pair(s, b)) != result


@pytest.mark.parametrize("duplicate", [False, True])
@pytest.mark.parametrize("fault", [
    "missing", "urn", "nonpower", "extra", "wrong-net", "different-package", "multimap",
    "double-geometry", "cross-net", "unknown-attribute", "missing-gate", "hierarchy",
])
def test_refusals(fault, duplicate):
    s, b = documents(duplicate)
    first, second = b.findall(".//signal")
    if fault == "missing":
        second.remove(second[0])
    if fault == "urn":
        b.find(".//element").set("library_urn", "revision2")
    if fault == "nonpower":
        s.find(".//pin").set("direction", "out")
    if fault == "extra":
        first.append(deepcopy(first[0]))
    if fault == "wrong-net":
        first.set("name", "NEIGHBOUR")
    if fault == "different-package":
        b.find(".//smd").set("x", "2")
    if fault == "multimap":
        s.find(".//connects").append(deepcopy(s.find(".//connect")))
    if fault == "double-geometry":
        for root in (s, b):
            root.find(".//package").append(deepcopy(root.find(".//smd")))
    if fault == "cross-net":
        second.append(deepcopy(first[0]))
    if fault == "unknown-attribute":
        first[0].set("route", "any")
    if fault == "missing-gate":
        s.find(".//instances").clear()
    if fault == "hierarchy":
        ET.SubElement(s.find(".//schematic"), "moduleinst")
    assert witnesses(pair(s, b)) is None


@pytest.mark.parametrize("feature", ["wire", "via", "polygon"])
def test_copper_disqualifies_empty_supply(feature):
    s, b = documents(False)
    ET.SubElement(b.find(".//signal"), feature)
    assert witnesses(pair(s, b)) is None


def test_unconnected_label_must_not_be_an_existing_schematic_net():
    s, b = documents(False)
    ET.SubElement(s.find(".//nets"), "net", name="vbat")
    assert witnesses(pair(s, b)) is None


def test_duplicate_needs_single_declaration_and_real_conflict():
    s, b = documents(True)
    seg = s.find(".//segment")
    seg.append(deepcopy(seg[0]))
    assert witnesses(pair(s, b)) is None
    seg.remove(seg[1])
    first = b.find(".//signal")
    first.remove(first[1])
    assert witnesses(pair(s, b)) is None
