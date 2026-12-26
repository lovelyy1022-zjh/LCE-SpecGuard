"""Independent synthetic cases; no archived design files needed."""
from pathlib import Path
from xml.etree import ElementTree as ET
import json
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import remnant
from geo_rebuild import insert
from reblind09.test_reblind_equivalence import fixture, raw
from field09.blind import _delete


def example(bottom=False):
    doc = fixture(("R1",))
    sets = doc["sch"].find(".//devicesets")
    sets.remove(sets.find("deviceset[@name='C']"))
    for i, seg in enumerate(doc["sch"].findall(".//segment")):
        ET.SubElement(seg, "wire", x1=("2.46", "7.54")[i], y1="2", x2=str(i*10), y2="2", layer="91")
    for i, wire in enumerate(doc["brd"].findall(".//signal/wire")):
        wire.set("x1", ("1.4", "2.6")[1-i if bottom else i])
        wire.set("x2", ("0", "4.1")[1-i if bottom else i])
        wire.set("layer", "16" if bottom else "1")
    if bottom:
        doc["brd"].find(".//element").set("rot", "MR0")
    return doc


@pytest.mark.parametrize("bottom", [False, True])
def test_no_installed_peer_before_after(bottom):
    doc = example(bottom)
    assert remnant.scan(raw(doc)) == []
    _delete(doc, "R1")
    damaged = raw(doc)
    hints = remnant.scan(damaged)
    assert raw(doc) == damaged and json.loads(json.dumps(hints))[0]["block"]
    assert len(hints) == 1 and hints[0]["ref"] == "R1" and hints[0]["alarm"]
    assert hints[0]["basis"] == "first" and hints[0]["slot"]["layer"] == ("16" if bottom else "1")
    options = remnant.slots(doc)
    assert len(options) == 1 and options[0]["center"] == (5, 2) and options[0]["t"] == (2, 7)
    insert(doc, dict(options[0], value="4700"))
    assert remnant.scan(raw(doc)) == []
    assert all(n.find(".//pinref").get("part") == "R1" for n in doc["sch"].findall(".//nets/net"))


def test_dangling_junction_does_not_require_free_wire():
    doc = example()
    _delete(doc, "R1")
    for i, seg in enumerate(doc["sch"].findall(".//segment")):
        x = ("2.46", "7.54")[i]
        ET.SubElement(seg, "junction", x=x, y="2")
        ET.SubElement(seg, "wire", x1=x, y1="2", x2=x, y2=str(4+i), layer="91")
    hints = remnant.scan(raw(doc))
    assert len(hints) == 1 and hints[0]["evidence"].count("junction") == 2
    assert len(remnant.slots(doc)) == 1
    # An intact three-way junction does not provide vacancy evidence.
    for i, seg in enumerate(doc["sch"].findall(".//segment")):
        x = seg.find("junction").get("x")
        ET.SubElement(seg, "wire", x1=x, y1="2", x2=x, y2=str(1-i), layer="91")
    assert not remnant.scan(raw(doc))


def test_missing_contactref_never_frees_present_pad():
    doc = example()
    sig = doc["brd"].find(".//signal")
    sig.remove(sig.find("contactref"))
    assert not remnant.scan(raw(doc)) and not remnant.slots(doc)
    # Even an incomplete schematic does not turn the installed land into a free pitch.
    _delete(doc, "R1")
    doc["brd"].find(".//elements").append(example()["brd"].find(".//element"))
    assert not remnant.slots(doc)


@pytest.mark.parametrize("why", ["via", "no route", "wrong net", "other layer"])
def test_partial_evidence_never_yields_writable_slot(why):
    doc = example()
    _delete(doc, "R1")
    sig = doc["brd"].find(".//signal")
    if why == "via":
        ET.SubElement(sig, "via", x="1.4", y="7")
    if why == "no route":
        sig.remove(sig.find("wire"))
    if why == "wrong net":
        sig.set("name", "UNRELATED")
    if why == "other layer":
        sig.find("wire").set("layer", "16")
    assert remnant.scan(raw(doc))[0]["block"]
    assert not remnant.slots(doc)


def test_deliberate_labelled_stubs_and_number_gap_are_not_a_slot():
    doc = example()
    _delete(doc, "R1")
    for seg in doc["sch"].findall(".//segment"):
        ET.SubElement(seg, "label", x=seg.find("wire").get("x1"), y="2")
    doc["brd"].find(".//signals").clear()
    for ref in ("R2", "R3"):
        ET.SubElement(doc["sch"].find(".//parts"), "part", name=ref)
    assert not remnant.scan(raw(doc)) and not remnant.slots(doc)


def test_unknown_reference_still_blocks_release():
    doc = example()
    _delete(doc, "R1")
    for ref in ("R4", "R10"):
        ET.SubElement(doc["sch"].find(".//parts"), "part", name=ref)
    hint, = remnant.scan(raw(doc))
    assert hint["block"] and not hint["alarm"] and not hint["ref"]
    assert remnant.slots(doc)[0]["ref"] == "R90001"


def test_replay_roles_archive():
    """Historical development cases only; measure blocks separately from exact alerts."""
    import os
    if os.environ.get("RUN_REMNANT_OLD") != "1":
        pytest.skip("opt-in previous roles09 archive")
    base = Path(__file__).resolve().parents[2]
    folder = base / "artifacts/roles09/run1"
    rows = json.loads((base/"09_agent/roles09/report.json").read_bytes())["rows"]
    main = [r for r in rows if r["group"] == "main"]
    residual = [r for r in rows if r["group"] == "residual"]
    released = [r for r in main if r["final"]["written"]]

    def count(items, after=False):
        blocks = true_blocks = localized = paired = hits = 0
        for row in items:
            path = folder/"decisions"/row["id"]/"new" if after else folder/"inbox"/row["id"]
            pair = {ext: (path/("board."+ext)).read_bytes() for ext in ("sch", "brd")}
            findings = remnant.scan(pair)
            expected = [t[5:] for t in row["truth"] if t.startswith("lost:")
                        and (not after or not row["final"]["ok"])]
            blocks += any(f["block"] for f in findings)
            true_blocks += bool(expected and any(f["block"] for f in findings))
            localized += bool(expected and any(f["ref"] in expected and f["alarm"] for f in findings))
            paired += bool(expected and any(f["slot"] for f in findings))
            hits += bool(expected)
        return len(items), hits, blocks, true_blocks, localized, paired

    assert count(released, True) == (55, 7, 7, 7, 3, 5)
    assert count(main) == (240, 120, 114, 114, 70, 79)
    assert count(residual) == (48, 12, 12, 12, 8, 9)
