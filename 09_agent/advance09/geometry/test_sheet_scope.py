"""Sheet scope, through-hole transitions, independent IO and tamper controls."""
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from advance09.geometry import recover as engine
from test_absence import example, raw
from staged09.test_bom_geometry import declaration, placed


def extra_page(doc):
    sheet = ET.Element("sheet")
    ET.SubElement(sheet, "instances")
    ET.SubElement(sheet, "nets")
    doc["sch"].find(".//sheets").insert(0, sheet)
    return sheet


def add_pair(sheet):
    for name, origin, end in (("3V3", "1", "3.54"), ("GND", "8.62", "12")):
        seg = ET.SubElement(ET.SubElement(sheet.find("nets"), "net", name=name), "segment")
        ET.SubElement(seg, "wire", x1=origin, x2=end, y1="6", y2="6", layer="91")
    return sheet


def test_insert_only_into_selected_late_sheet(tmp_path):
    doc = example()
    for _ in range(4):
        extra_page(doc)
    unused = extra_page(doc)
    seg = ET.SubElement(ET.SubElement(unused.find("nets"), "net", name="GND"), "segment")
    ET.SubElement(seg, "wire", x1="1", x2="2", y1="2", y2="2", layer="91")
    data = raw(doc)
    pair, info = engine.propose(data, declaration())
    assert pair and info["strict"] and info["unusedModel"]
    assert info["sheet"] == 6 and info["sheetCount"] == 6 and info["sheetCandidates"] == [6]
    assert info["sheetEvidence"]["sharedNets"] == 1
    sets = ET.fromstring(pair["sch"]).findall(".//sheets/sheet")
    assert ET.tostring(sets[0]) == ET.tostring(unused)
    assert sets[-1].find("instances/instance[@part='C37']") is not None
    assert len(sets[-1].findall(".//pinref[@part='C37']")) == 2
    reopened = engine.geo.gate.snapshot(tmp_path/"saved", pair)
    assert engine.verified(data, reopened, declaration())
    assert engine.undo(data, reopened, declaration()) == data == raw(doc)


def test_multiple_matching_pages_cannot_share_a_location():
    doc = example()
    add_pair(extra_page(doc))
    candidate, info = engine.propose(raw(doc), declaration())
    assert not candidate and info["sheetCandidates"] == [1, 2] and info["reason"] == "competing sheets"
    data, pos = placed(doc, duplicate=False)
    assert not engine.propose(data, declaration(placement=pos))[0]


def test_half_an_endpoint_on_each_sheet_is_not_a_pair():
    doc = example()
    other = extra_page(doc)
    net = doc["sch"].findall(".//sheets/sheet")[1].find("nets/net[@name='3V3']")
    for seg in net.findall("segment"):
        for wire in list(seg.findall("wire")):
            seg.remove(wire)
            new = ET.SubElement(ET.SubElement(other.find("nets"), "net", name="3V3"), "segment")
            new.append(wire)
    assert not engine.propose(raw(doc), declaration())[0]


@pytest.mark.parametrize("problem", ["off-sheet pin", "duplicate gate", "duplicate net", "duplicate signal"])
def test_invalid_sheet_identity(problem):
    doc = example()
    other = extra_page(doc)
    if problem == "off-sheet pin":
        net = ET.SubElement(other.find("nets"), "net", name="GND")
        ET.SubElement(ET.SubElement(net, "segment"), "pinref", part="U1", pin="GND", gate="G")
    elif problem == "duplicate gate":
        ET.SubElement(other.find("instances"), "instance", part="U1", x="1", y="1", gate="G")
    elif problem == "duplicate net":
        for _ in range(2):
            ET.SubElement(other.find("nets"), "net", name="GND")
    else:
        ET.SubElement(doc["brd"].find(".//signals"), "signal", name="GND")
    assert not engine.propose(raw(doc), declaration())[0]


@pytest.mark.parametrize("change", ["move", "wire", "contact", "unselected"])
def test_unselected_sheet_and_object_rollback(change):
    doc = example()
    page = extra_page(doc)
    ET.SubElement(page.find("nets"), "net", name="TEST")
    before = raw(doc)
    pair, _ = engine.propose(before, declaration())
    assert pair
    target = "brd" if change == "contact" else "sch"
    root = ET.fromstring(pair[target])
    if change == "move":
        a, b = root.findall(".//sheets/sheet")
        part = b.find(".//instance[@part='C37']")
        b.find("instances").remove(part)
        a.find("instances").append(part)
    elif change == "wire":
        root.find(".//wire").set("x1", "999")
    elif change == "contact":
        root.find(".//contactref").set("pad", "99")
    else:
        root.find(".//net[@name='TEST']").set("class", "1")
    tampered = dict(pair, **{target: ET.tostring(root)})
    assert not engine.verified(before, tampered, declaration())
    with pytest.raises(ValueError):
        engine.undo(before, tampered, declaration())
    assert raw(doc) == before


def through():
    doc = example()
    doc["sch"].find(".//device").set("package", "C-TH")
    pkg = doc["brd"].find(".//package")
    pkg.set("name", "C-TH")
    for pad in pkg.findall("smd"):
        pad.tag = "pad"
        for key in ("dx", "dy", "layer"):
            del pad.attrib[key]
        pad.attrib.update(drill="0.3", diameter="0.6")
    for net, x, y in (("3V3", "1.4", "5"), ("GND", "2.6", "6")):
        node = doc["brd"].find(f".//signal[@name='{net}']")
        ET.SubElement(node, "wire", x1=x, x2=x, y1="7", y2=y, layer="16", width="0.15")
    extra_page(doc)
    return doc, declaration(package="C-TH", mpn="")


def test_two_plated_transitions_without_any_single_layer_leaf():
    doc, bill = through()
    pair, info = engine.propose(raw(doc), bill)
    assert pair and info["strict"] and info["drilled"] and info["unusedModel"]
    assert info["sheetEvidence"]["transitions"] == 2 and info["leaves"] == 0
    assert engine.undo(raw(doc), pair, bill) == raw(doc)


@pytest.mark.parametrize("problem", ["via", "foreign", "bends"])
def test_unproven_through_hole(problem):
    doc, bill = through()
    net = doc["brd"].find(".//signal[@name='GND']")
    if problem == "via":
        ET.SubElement(net, "via", x="2.6", y="7", drill="0.3")
    elif problem == "foreign":
        ET.SubElement(net, "wire", x1="1.4", x2="1.4", y1="7", y2="8", layer="2", width="0.12")
    else:
        for wire in doc["brd"].findall(".//wire"):
            wire.set("layer", "1")
    assert not engine.propose(raw(doc), bill)[0]


def test_registered_placement_and_trimmer_veto():
    doc = example()
    data, pos = placed(doc)
    bill = declaration(placement=pos)
    output, info = engine.propose(data, bill)
    assert output and info["usedPlacement"] and info["sheet"] == 1
    assert not engine.propose(data, declaration(placement=pos, role="trimmer"))[0]
    assert not engine.propose(data, declaration(placement=dict(pos, strong=False)))[0]


def test_duplicate_through_locations_are_rejected():
    doc, bill = through()
    doc["brd"].find(".//signal[@name='3V3']/wire[@layer='16']").set("y2", "6")
    pair, info = engine.propose(raw(doc), bill)
    assert not pair and info["candidates"] == 2


def test_labelled_disconnected_branch_with_opposed_tails():
    doc = example()
    first, other = [doc["sch"].find(f".//net[@name='{net}']/segment")
                    for net in ("3V3", "GND")]
    terminal = first.find("pinref")
    first.remove(terminal)
    ET.SubElement(doc["sch"].find(".//net[@name='3V3']"), "segment").append(terminal)
    first.find("wire").set("x2", "0.5")
    for seg, x in ((first, "0.5"), (other, "10")):
        ET.SubElement(seg, "label", x=x, y="2", layer="95")
    pair, info = engine.propose(raw(doc), declaration())
    assert pair and info["strict"] and info["sheetEvidence"]["labelledPair"]
    first.find("label").set("x", "2.46")
    assert not engine.propose(raw(doc), declaration())[0]


def calibrated():
    data, pos = placed(example())
    return data, dict(pos, conflicts=1, anchors=4, localConflict=False,
                      transform=dict(angle=90, dx=1.25, dy=-4.6))


def test_face_outlier_is_isolated_but_receipt_retained():
    data, pos = calibrated()
    expected = {**pos, "transform": dict(pos["transform"])}
    bill = declaration(placement=pos)
    pair, info = engine.propose(data, bill)
    assert pair and info["usedPlacement"] and info["strict"]
    assert info["sheetEvidence"]["faceConflicts"] == 1
    assert engine.verified(data, pair, bill)
    assert engine.undo(data, pair, bill) == data and pos == expected


@pytest.mark.parametrize("bad", [
    {"strong": False}, {"conflicts": -1}, {"conflicts": 2}, {"anchors": 3},
    {"anchors": True}, {"localConflict": True}, {"localConflict": None},
    {"transform": None}, {"transform": {}}, {"transform": {"angle": 0, "dx": 1}},
    {"transform": {"angle": 181, "dx": 0, "dy": 0}},
    {"transform": {"angle": 0, "dx": float("nan"), "dy": 0}},
    {"localConflict": True, "conflicts": 0},
])
def test_invalid_calibration_does_not_fall_back(bad):
    data, pos = calibrated()
    pair, _ = engine.propose(data, declaration(placement=pos))
    failed = declaration(placement=dict(pos, **bad))
    assert not engine.propose(data, failed)[0]
    assert not engine.verified(data, pair, failed)
    with pytest.raises(ValueError):
        engine.undo(data, pair, failed)


def test_legacy_conflict_is_not_a_calibration():
    data, pos = placed(example())
    assert not engine.propose(data, declaration(placement=dict(pos, anchors=9, conflicts=1)))[0]
