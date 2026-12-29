"""Isolated controls for the inverse search. No external inputs or model calls."""
from copy import deepcopy
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from proof09.shape import shape_proof as proof
from advance09.geometry.test_sheet_scope import through, declaration, extra_page, placed
from advance09.assembly.bom import load
from advance09.test_synthetic_triple import intact, damaged, BOM, SITES
from field09 import blind
from reblind09.equivalence import assess
from test_absence import example, raw
import staged_repair


def stripe(doc, x="1.80", curve="0"):
    seg = doc["brd"].find(".//signal[@name='aux1']")
    ET.SubElement(seg, "wire", x1=x, x2=x, y1="6", y2="8", width="0.08", curve=curve, layer="1")
    return doc


def test_no_template_triple_rectangular_search(tmp_path):
    doc = stripe(intact())
    before = damaged(doc)
    bill = load(BOM)
    opens = staged_repair.contacts(before)
    assert opens == {"open:R2.1": "X"}
    connected, edit = staged_repair.modify(tmp_path/"contact", before, opens)
    assert edit["kept"]
    pair, edit = staged_repair.modify(tmp_path/"value", connected, {"common:R1": "2k"})
    assert edit["kept"] and not proof.joint.propose(pair, bill)[0]
    new, info = proof.propose(pair, bill)
    assert info["unusedModel"] and info["strict"]
    assert info["jointEvidence"]["tracedPads"] == 2
    assert info["jointEvidence"]["shapeBasis"] == "native"
    saved = proof.geo.gate.snapshot(tmp_path/"restored", new)
    assert assess(blind._serialize(doc), saved, SITES)["equivalent"]
    assert proof.undo(pair, saved, bill) == pair
    assert not proof.verified(before, saved, bill)


@pytest.mark.parametrize("problem", ["move", "other-sheet", "wire", "gate", "duplicate"])
def test_undo_refuses_collateral_changes(problem):
    doc = stripe(example())
    page = extra_page(doc)
    ET.SubElement(page.find("nets"), "net", name="EXTRA")
    before = raw(doc)
    bill = declaration()
    candidate, info = proof.propose(before, bill)
    assert info["strict"] and info["sheet"] == 2
    assert proof.undo(before, candidate, bill) == before
    changed = blind._parse(candidate)
    if problem == "move":
        changed["brd"].find(".//element[@name='J1']").set("x", "80")
    elif problem == "other-sheet":
        changed["sch"].find(".//net[@name='EXTRA']").set("class", "1")
    elif problem == "wire":
        changed["brd"].find(".//wire").set("x1", "66")
    elif problem == "gate":
        changed["sch"].find(".//instance[@part='C37']").set("gate", "wrong")
    else:
        parts = changed["sch"].find(".//parts")
        parts.append(deepcopy(parts.find("part[@name='C37']")))
    with pytest.raises(ValueError):
        proof.undo(before, blind._serialize(changed), bill)
    assert raw(doc) == before


@pytest.mark.parametrize("edit", ["x", "side", "rotation", "unit", "q", "anchors", "conflicts"])
def test_no_fallback_from_bad_registration(edit):
    pair, pos = placed(stripe(example()), duplicate=False)
    values = dict(x=2.1, side="back", rotation=90, unit="mil", q=2200, anchors=1, conflicts=1)
    pos[edit] = values[edit]
    assert not proof.propose(pair, declaration(placement=pos))[0]


def test_gauge_only_is_not_a_part_number():
    doc, _ = through()
    pair = raw(doc)
    bill = declaration(package="Through Hole,P=1.2mm", mpn="")
    assert not proof.joint.propose(pair, bill)[0]
    result, info = proof.propose(pair, bill)
    assert info["materialized"] and info["drilled"] and not info["strict"]
    assert info["jointEvidence"]["shapeBasis"] == "gauge"
    assert proof.undo(pair, result, bill) == pair
    assert not proof.propose(pair, declaration(package="THT,P=1.8mm", mpn=""))[0]


@pytest.mark.parametrize("problem", ["foreign", "arc", "via", "shift", "wrong-net", "dnp",
                                     "duplicate", "overlap", "rotated", "changed-library"])
def test_confirm_both_endpoints_and_no_overlap(problem):
    doc = stripe(example())
    brd, sch = doc["brd"], doc["sch"]
    bill = declaration()
    if problem == "foreign":
        stripe(doc, "1.65")
    elif problem == "arc":
        stripe(doc, "1.80", "70")
    elif problem == "via":
        ET.SubElement(brd.find(".//signal"), "via", x="1.40", y="7", drill="0.1")
    elif problem == "shift":
        brd.find(".//signal[@name='GND']/wire").set("x1", "2.61")
    elif problem == "wrong-net":
        brd.find(".//signal[@name='3V3']").set("name", "OTHER")
    elif problem == "dnp":
        bill["C37"]["dnp"] = True
    elif problem == "duplicate":
        bill["C38"] = dict(bill["C37"])
    elif problem == "overlap":
        brd.find(".//package/smd").set("dx", "2.4")
    elif problem == "rotated":
        brd.find(".//package/smd").set("rot", "R90")
    else:
        sch.find(".//library").set("urn", "unknown")
    before = raw(doc)
    assert proof.propose(before, bill)[0] is None
    assert before == raw(doc)


def test_two_labelled_wires_need_two_free_copper_contacts():
    doc = example()
    for net, x in (("3V3", "0"), ("GND", "10")):
        seg = doc["sch"].find(f".//net[@name='{net}']/segment")
        ET.SubElement(seg, "label", x=x, y="2", size="1.27", layer="95")
    pair, bill = raw(doc), declaration()
    assert not proof.joint.propose(pair, bill)[0]
    candidate, info = proof.propose(pair, bill)
    assert info["strict"] and info["sheetEvidence"]["labelledPair"]
    assert proof.undo(pair, candidate, bill) == pair
    sig = doc["brd"].find(".//signal[@name='GND']")
    ET.SubElement(sig, "wire", x1="2.6", x2="2.6", y1="7", y2="8", width="0.1", layer="1")
    assert not proof.propose(raw(doc), bill)[0]


def signed():
    data, pose = placed(example(), duplicate=False)
    doc = blind._parse(data)
    schema, board = doc["sch"], doc["brd"]
    ds = schema.find(".//deviceset[@prefix='C']")
    ds.set("name", "CAP_TANTALUM")
    ds.find("devices/device").set("name", "SMALL")
    sym = schema.find(".//symbol[@name='C']")
    fp = board.find(".//package[@name='0603']")
    for old, polarity in [("1", "+"), ("2", "-")]:
        sym.find(f"pin[@name='{old}']").set("name", polarity)
        ds.find(f".//connect[@pin='{old}']").attrib.update(pin=polarity, pad=polarity)
        fp.find(f"smd[@name='{old}']").set("name", polarity)
    return doc, declaration(device="CAP_TANTALUMSMALL", placement=pose, mpn="DEMO")


@pytest.mark.parametrize("fault", [None, "inverted", "weak", "missing", "wrong", "unsigned"])
def test_polar_orientation_requires_registration_and_remains_a_preview(fault):
    doc, bill = signed()
    row = bill["C37"]
    if fault == "weak":
        row["placement"]["anchors"] = 2
    elif fault == "missing":
        row.pop("placement")
    elif fault == "wrong":
        row["device"] = "INVALID"
    elif fault == "inverted":
        for link in doc["sch"].findall(".//deviceset[@prefix='C']//connect"):
            link.set("pad", "+" if link.attrib["pin"] == "-" else "-")
    elif fault == "unsigned":
        doc["brd"].find(".//smd[@name='+']").set("name", "1")
    pair = raw(doc)
    result, info = proof.propose(pair, bill)
    assert not info["strict"]
    if fault:
        assert not result
    else:
        assert info["usedPlacement"] and info["jointEvidence"]["shapeBasis"] == "polar"
        assert proof.undo(pair, result, bill) == pair
        assert ET.fromstring(result["brd"]).find(
            ".//signal[@name='3V3']/contactref[@element='C37']").get("pad") == "+"


def test_asymmetric_origins_stay_as_hypotheses_only():
    doc = stripe(example())
    sym = doc["sch"].find(".//symbol[@name='C']")
    for pin in sym.findall("pin"):
        pin.set("x", str(float(pin.attrib["x"])+.25))
    pair = raw(doc)
    result, info = proof.propose(pair, declaration())
    assert not result and not info["strict"]
    alternates = info["jointEvidence"]["poseAlternatives"]
    assert len({s["schematic"] for s in alternates}) == 2
    assert len({s["board"] for s in alternates}) == 1


def test_binding_depends_on_pad_shape_not_library_label():
    doc = example()
    ds = doc["sch"].find(".//deviceset[@prefix='C']")
    ds.set("name", "CAP")
    ds.find("devices/device").attrib.update(name="0603-CAP", package="0603-CAP")
    fp = doc["brd"].find(".//package[@name='0603']")
    fp.set("name", "0603-CAP")
    for pad, x in zip(fp.findall("smd"), ("-0.85", "0.85")):
        pad.attrib.update(x=x, dx="1.1", dy="1")
    for net, x in (("3V3", "1.15"), ("GND", "2.85")):
        doc["brd"].find(f".//signal[@name='{net}']/wire").set("x1", x)
    bill = declaration()
    pair = raw(doc)
    result, info = proof.propose(pair, bill)
    assert info["strict"] and info["unusedModel"]
    assert info["jointEvidence"]["shapeBasis"] == "measured"
    assert proof.undo(pair, result, bill) == pair
    fp.find("smd").set("dx", "1.08")
    fp.findall("smd")[1].set("dx", "1.08")
    assert not proof.propose(raw(doc), bill)[0]


def test_mirrored_free_ends_no_placement():
    doc = stripe(example())
    for wire in doc["brd"].findall(".//signal/wire"):
        wire.set("layer", "16")
    pair, bill = raw(doc), declaration()
    result, info = proof.propose(pair, bill)
    assert info["strict"] and not info["usedPlacement"]
    assert ET.fromstring(result["brd"]).find(".//element[@name='C37']").get("rot").startswith("MR")
    assert proof.undo(pair, result, bill) == pair


def test_rival_page_is_never_resolved_by_order():
    doc = stripe(example())
    sheet = doc["sch"].find(".//sheet")
    other = deepcopy(sheet)
    for n in list(other.find("instances")):
        other.find("instances").remove(n)
    for net in list(other.find("nets")):
        if net.get("name") not in ("3V3", "GND"):
            other.find("nets").remove(net)
            continue
        for seg in net.findall("segment"):
            for ref in seg.findall("pinref"):
                seg.remove(ref)
    sheets = doc["sch"].find(".//sheets")
    sheets.append(other)
    for _ in range(2):
        candidate, info = proof.propose(raw(doc), declaration())
        assert not candidate and info["sheetCandidates"] == [1, 2]
        sheets.remove(sheet)
        sheets.append(sheet)


def test_polar_no_orientation_displays_both_hypotheses_without_edits():
    doc, bill = signed()
    del bill["C37"]["placement"]
    data = raw(doc)
    result, info = proof.propose(data, bill)
    assert result is None and info["jointEvidence"]["polarityUnverified"]
    choices = info["jointEvidence"]["poseAlternatives"]
    assert {s["placement"] for s in choices} == {"R0", "R180"}
    assert data == raw(doc)


@pytest.mark.parametrize("changed", ["board", "placement", "bom", "arc", "side"])
def test_new_binding_reverified_before_rollback(changed):
    doc, bill = signed()
    data = raw(doc)
    result, info = proof.propose(data, bill)
    assert result and not info["strict"]
    if changed == "board":
        doc["brd"].find(".//element").set("x", "999")
    if changed == "placement":
        bill["C37"]["placement"]["rotation"] = 180
    if changed == "bom":
        bill["C37"]["q"] = 10
    if changed == "arc":
        stripe(doc, curve="130")
    if changed == "side":
        bill["C37"]["placement"]["side"] = "back"
    assert not proof.verified(raw(doc), result, bill)
