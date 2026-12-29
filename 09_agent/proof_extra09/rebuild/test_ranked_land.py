"""No reference drawings or network access."""
from pathlib import Path
from xml.etree import ElementTree as ET
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from proof_extra09.rebuild import ranked_land as land
from advance09.geometry.test_sheet_scope import through
from test_absence import raw


def upright():
    doc, bill = through()
    ds = doc["sch"].find(".//deviceset")
    ds.attrib.update(name="R", prefix="R")
    pkg = doc["brd"].find(".//package")
    ET.SubElement(pkg, "text", layer="25", x="0", y="1").text = ">NAME"
    ET.SubElement(pkg, "text", layer="27", x="0", y="-1").text = ">VALUE"
    return doc, {"R9": dict(bill["C37"], q=10000)}


def test_legend_preserves_two_hypotheses_and_rolls_back(tmp_path):
    doc, bill = upright()
    pair = raw(doc)
    preview, status = land.preview(pair, bill, "R9")
    assert preview and len(status["choices"]) == 2 and not status["approved"]
    assert status["choices"][status["selected"]]["placement"] == "R0"
    reopened = land.geo.gate.snapshot(tmp_path/"review", preview)
    assert land.undo(pair, reopened, bill, "R9") == pair
    changed = ET.fromstring(reopened["brd"])
    changed.find(".//element[@name='J1']").set("x", "-72")
    with pytest.raises(ValueError):
        land.undo(pair, dict(reopened, brd=ET.tostring(changed)), bill, "R9")


@pytest.mark.parametrize("fault", ["label", "conflict", "unfitted", "pin", "two", "wrong"])
def test_witness_veto(fault):
    doc, bill = upright()
    if fault == "label":
        doc["brd"].find(".//package/text").set("rot", "R180")
    elif fault == "conflict":
        bill["R9"]["conflicts"] = ["unresolved"]
    elif fault == "unfitted":
        bill["R9"]["dnp"] = True
    elif fault == "pin":
        doc["sch"].find(".//connect").set("pad", "unknown")
    elif fault == "two":
        bill["R10"] = dict(bill["R9"])
    candidate, state = land.preview(raw(doc), bill, "R7" if fault == "wrong" else "R9")
    assert not candidate and not state["approved"]


def test_alignment_requires_single_straight_incoming_trace():
    board = ET.fromstring('<eagle><signals><signal name="VDD"><wire x1="1" y1="0" x2="2" y2="0"/>'
                          '</signal></signals></eagle>')
    doc = dict(brd=board)
    assert land._tails(doc, (3, 0), (2, 0), "VDD")
    assert not land._tails(doc, (2, 1), (2, 0), "VDD")
    assert not land._tails(doc, (1, 0), (2, 0), "VDD")
    assert not land._tails(doc, (3, 0), (2, 0), "OTHER")
    board.find(".//wire").set("curve", "90")
    assert not land._tails(doc, (3, 0), (2, 0), "VDD")


def test_arc_bound_local_and_remote():
    board = ET.fromstring('<eagle><signals><signal name="VDD"><wire x1="1" y1="0" x2="2" y2="0" '
                          'layer="2" width=".1" curve="45"/></signal></signals></eagle>')
    pad = ET.Element("pad", drill="0.8")
    assert land._clearance(dict(brd=board), "OTHER", (8, 0), pad, {})
    assert not land._clearance(dict(brd=board), "OTHER", (1.5, 0.5), pad, {})
    board.find(".//wire").set("curve", "190")
    assert not land._clearance(dict(brd=board), "OTHER", (8, 0), pad, {})


def test_direction_requires_consensus_on_selected_sheet():
    root = ET.fromstring("<eagle><drawing><schematic><sheets><sheet><instances/>"
                         "</sheet></sheets></schematic></drawing></eagle>")
    sheet = root.find(".//instances")
    slot = dict(kind="C", rot="R0", sheet=1, drilled=False)
    for n in (1, 2, 3):
        ET.SubElement(sheet, "instance", part=f"C{n}")
    assert land._rank(dict(sch=root), slot, {}) == "same-sheet direction"
    ET.SubElement(sheet, "instance", part="C4", rot="R180")
    assert not land._rank(dict(sch=root), slot, {})
