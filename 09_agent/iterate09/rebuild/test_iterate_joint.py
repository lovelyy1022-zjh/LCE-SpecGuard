"""Isolated synthetic controls for the geometry and metadata transactions."""
from copy import deepcopy
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from iterate09.rebuild import joint
from advance09.geometry.test_sheet_scope import calibrated, through, declaration, placed
from advance09.assembly.bom import load
from advance09.test_synthetic_triple import intact, damaged, BOM, SITES
from advance09.test_advance_flow import annotated
from field09 import blind
from reblind09.equivalence import assess
from test_absence import raw, example
import staged_repair


def test_fresh_contacts_then_nominal_then_joint(tmp_path):
    doc = intact()
    doc["sch"].find(".//net[@name='X']").set("name", "3V3")
    merged = deepcopy(doc)
    off = merged["brd"].find(".//signal[@name='X']")
    merged["brd"].find(".//signal[@name='3V3']").extend(off)
    merged["brd"].find(".//signals").remove(off)
    before = blind._parse(damaged(doc))
    off = before["brd"].find(".//signal[@name='X']")
    before["brd"].find(".//signal[@name='3V3']").extend(off)
    before["brd"].find(".//signals").remove(off)
    data, bill = blind._serialize(before), load(BOM)
    copy, info = joint.propose(data, bill)
    assert not copy and info["jointEvidence"]["blockedByOpen"]
    opens = staged_repair.contacts(data)
    assert opens == {"open:R2.1": "3V3"}
    rerouted, step = staged_repair.modify(tmp_path/"contacts", data, opens)
    assert step["kept"]
    state, step = staged_repair.modify(tmp_path/"values", rerouted, {"common:R1": "2k"})
    assert step["kept"]
    candidate, detail = joint.propose(state, bill)
    assert detail["strict"] and detail["unusedModel"] and detail["sheet"] == 2
    assert detail["jointEvidence"]["openNetworks"] == 0
    saved = joint.geo.gate.snapshot(tmp_path/"geometry", candidate)
    assert assess(blind._serialize(merged), saved, SITES)["equivalent"]
    assert joint.undo(state, saved, bill) == state
    assert not joint.verified(data, saved, bill)
    tampered = blind._parse(saved)
    tampered["brd"].find(".//element[@name='J1']").set("x", "9")
    with pytest.raises(ValueError):
        joint.undo(state, blind._serialize(tampered), bill)


@pytest.mark.parametrize("at,arc,expected", [("1.8","0",True), ("1.65","0",False),
                                             ("1.8","45",False), ("1.8","270",False)])
def test_registered_rectangle_vs_foreign_trace(at, arc, expected):
    doc = example()
    net = doc["brd"].find(".//signal[@name='aux1']")
    ET.SubElement(net, "wire", x1=at, x2=at, y1="6", y2="8", width="0.08", curve=arc, layer="1")
    data, pos = placed(doc, duplicate=False)
    bill = declaration(placement=pos)
    assert joint.prior.propose(data, bill)[0] is None
    result, info = joint.propose(data, bill)
    assert bool(result) == expected
    if expected:
        assert info["jointEvidence"]["rectangular"] and info["strict"]
        assert joint.undo(data, result, bill) == data


@pytest.mark.parametrize("problem", ["local", "anchors", "transform", "nominal", "ratio"])
def test_placement_veto(problem):
    data, pos = calibrated()
    pos.update({"local": {"localConflict": True}, "anchors": {"anchors": 2},
                "transform": {"transform": None}, "nominal": {"q": 3300},
                "ratio": {"conflicts": 2}}[problem])
    assert not joint.propose(data, declaration(placement=pos))[0]


def test_inner_layer_hole_transition_and_foreign_copper():
    doc, bill = through()
    for wire in doc["brd"].findall(".//wire[@layer='16']"):
        wire.set("layer", "2")
    # Add a bend to each top trace, so an outer leaf alone cannot qualify it.
    for name, x, y in (("3V3", "1.4", "9"), ("GND", "2.6", "8")):
        sig = doc["brd"].find(f".//signal[@name='{name}']")
        ET.SubElement(sig, "wire", x1=x, x2=x, y1="7", y2=y, layer="1", width="0.1")
    before = raw(doc)
    result, info = joint.propose(before, bill)
    assert result and info["strict"] and info["sheetEvidence"]["transitions"] == 2
    assert joint.undo(before, result, bill) == before
    ET.SubElement(doc["brd"].find(".//signal[@name='aux1']"), "wire",
                  x1="1.4", x2="1.4", y1="7", y2="8", layer="3", width="0.1")
    assert not joint.propose(raw(doc), bill)[0]


def technology(rot="R90", anchor=False):
    data, item = annotated()
    doc = blind._parse(data)
    element = doc["brd"].find(".//element[@name='R1']")
    element.set("rot", rot)
    if anchor:
        lib = ET.SubElement(ET.SubElement(doc["brd"].find(".//board"), "libraries"), "library", name="l")
        package = ET.SubElement(ET.SubElement(lib, "packages"), "package", name="0603")
        ET.SubElement(package, "text", x="1", y="2", layer="27", size="1.27", rot="R90").text = ">SPICEPREFIX"
    return joint.geo.gate.serial(doc), item


@pytest.mark.parametrize("turn,layer", [("R0","27"), ("R180","27"), ("MR90","28"), ("MR270","28")])
def test_evidence_tracks_board_face_and_turn(turn, layer):
    pair, item = technology(turn)
    updated, status = joint.restore(pair, "R1", item)
    assert status == "semantic" and joint.validate(pair, updated, "R1", item)
    details = joint.pose_evidence(pair, "R1", item)
    assert not details["certified"] and not details["anchors"]
    assert details["rotation"] == turn and details["layer"] == layer
    element = ET.fromstring(updated["brd"]).find(".//element[@name='R1']")
    for node in element.findall("attribute"):
        assert node.get("layer") == layer and node.get("rot", "R0") == turn
        assert node.get("display") == "off" and node.get("x") == element.get("x")


def test_explicit_anchor_and_ambiguous_anchor_rejection():
    pair, item = technology("MR90", True)
    updated, status = joint.restore(pair, "R1", item)
    assert status == "semantic"
    node = ET.fromstring(updated["brd"]).find(".//attribute[@name='SPICEPREFIX']")
    assert (node.get("x"), node.get("y"), node.get("rot")) == ("2", "3", "MR180")
    assert joint.pose_evidence(pair, "R1", item)["anchors"] == ["SPICEPREFIX"]
    tree = blind._parse(pair)
    pkg = tree["brd"].find(".//package")
    pkg.append(deepcopy(pkg.find("text")))
    duplicate = joint.geo.gate.serial(tree)
    assert joint.restore(duplicate, "R1", item) == (duplicate, "unconfirmed")


@pytest.mark.parametrize("field,value", [("x","18"), ("y","-5"), ("rot","MR270"),
                                          ("layer","27"), ("display","on"), ("value","X")])
def test_failed_metadata_validation(field, value):
    pair, item = technology("MR90")
    result, status = joint.restore(pair, "R1", item)
    assert status == "semantic"
    tree = blind._parse(result)
    tree["brd"].find(".//attribute[@name='SPICEPREFIX']").set(field, value)
    assert not joint.validate(pair, joint.geo.gate.serial(tree), "R1", item)
    assert not joint.validate(pair, result, "R1", dict(item, dnp=True))
    assert joint.restore(pair, "R1", dict(item, attrs={})) == (pair, "unconfirmed")
    assert joint.restore(result, "R1", item) == (result, "occupied")


def test_metadata_is_a_veto_not_an_invented_location():
    doc = example()
    groups = doc["sch"].find(".//devicesets")
    source = groups.find("deviceset[@name='C']")
    other = deepcopy(source)
    other.set("name", "GENERIC-C")
    groups.append(other)
    for ds, option in ((source, "NONE"), (other, "ALTERNATE")):
        tech = ET.SubElement(ET.SubElement(ds.find("devices/device"), "technologies"), "technology", name="")
        for name, value in (("SPICEPREFIX", "C"), ("SPICEMODEL", option)):
            ET.SubElement(tech, "attribute", name=name, value=value, constant="no")
    data = raw(doc)
    ambiguous = declaration()
    assert joint.propose(data, ambiguous)[1]["candidates"] == 2
    bill = declaration(dnp=False, conflicts=[], attrs={"SPICEMODEL": "NONE", "SPICEPREFIX": "C"})
    candidate, info = joint.propose(data, bill)
    assert candidate and info["metadataPreview"] and info["jointEvidence"]["models"] == 2
    assert info["jointEvidence"]["compatibleModels"] == 1
    restored, status = joint.restore(candidate, "C37", bill["C37"])
    assert status == "semantic" and joint.validate(candidate, restored, "C37", bill["C37"])
    assert not joint.verified(data, restored, bill)
    changed = blind._parse(restored)
    changed["brd"].find(".//element[@name='J1']").set("x", "-9")
    assert not joint.validate(candidate, blind._serialize(changed), "C37", bill["C37"])
    bill["C37"]["attrs"]["SPICEMODEL"] = "CONFLICT"
    assert not joint.propose(data, bill)[0]


def test_projected_ground_lead_stays_preview_only():
    doc, bill = through()
    for label in ("3V3", "GND"):
        signal = doc["brd"].find(f".//signal[@name='{label}']")
        for wire in signal.findall("wire"):
            if label == "GND" or wire.get("layer") == "16":
                signal.remove(wire)
    ground = doc["brd"].find(".//signal[@name='GND']")
    for layer in ("1", "16"):
        polygon = ET.SubElement(ground, "polygon", layer=layer, width="0.12", pour="solid")
        for x, y in (("2", "6.4"), ("3.2", "6.4"), ("3.2", "7.6"), ("2", "7.6")):
            ET.SubElement(polygon, "vertex", x=x, y=y)
    before = raw(doc)
    result, info = joint.propose(before, bill)
    assert result and info["plane"] and info["drilled"] and not info["strict"]
    assert joint.undo(before, result, bill) == before
    ground.find("polygon[@layer='16']").set("pour", "cutout")
    assert not joint.propose(raw(doc), bill)[0]
