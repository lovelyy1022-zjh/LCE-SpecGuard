"""Synthetic two-sheet EAGLE regression. No project files or external services."""
from copy import deepcopy
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import advance_repair as repair
import advance_grade as grade
from field09 import blind
from fresh_single import classes
from test_absence import example
from test_staged import drawn

BOM = b"Qty,Value,Parts,Package\n1,100nF,C1,0603\n1,2k,R1,0805\n1,10k,R2,0805\n"
SITES = ["lost:C1", "common:R1", "open:R2.1"]


def intact():
    """Complete a capacitor circuit and give the resistor fixture its own routed page."""
    doc = example()
    sch, brd = doc["sch"], doc["brd"]
    ET.SubElement(sch.find(".//parts"), "part", name="C1", library="passives",
                  deviceset="C", device="", value="100nF")
    ET.SubElement(sch.find(".//instances"), "instance", part="C1", gate="G", x="5", y="2")
    ET.SubElement(brd.find(".//elements"), "element", name="C1", library="passives",
                  package="0603", value="100nF", x="2", y="7")
    for pad, net in (("1", "3V3"), ("2", "GND")):
        segment = sch.find(f".//net[@name='{net}']/segment")
        signal = brd.find(f".//signal[@name='{net}']")
        ET.SubElement(segment, "pinref", part="C1", gate="G", pin=pad)
        ET.SubElement(signal, "contactref", element="C1", pad=pad)

    # Give drawn() actual symbol pins, footprint pads and two independent X/Y traces.
    resistors = blind._parse(drawn(False, "2k", "10k"))
    schematic, board = resistors["sch"], resistors["brd"]
    lib = schematic.find(".//library")
    ds = lib.find("devicesets/deviceset")
    ds.set("prefix", "R")
    ds.find("devices/device").set("package", "0805")
    symbol = ET.SubElement(ET.SubElement(lib, "symbols"), "symbol", name="R")
    ET.SubElement(ET.SubElement(ds, "gates"), "gate", name="g", symbol="R", x="0", y="0")
    physical = ET.SubElement(brd.find(".//libraries"), "library", name="l")
    package = ET.SubElement(ET.SubElement(physical, "packages"), "package", name="0805")
    sheet = schematic.find(".//sheet")
    instances = ET.Element("instances")
    sheet.insert(0, instances)
    for i, element in enumerate(board.findall(".//element")):
        element.attrib.update(x="14", y=str(12+i*6), package="0805")
        ET.SubElement(instances, "instance", part=element.get("name"), gate="g", x="5.08", y=str(i*10))
    for pad, net, offset, x, px in (("1", "X", "-5.08", "0", "13"), ("2", "Y", "5.08", "10.16", "15")):
        ET.SubElement(symbol, "pin", name=pad, x=offset, y="0", direction="pas")
        ET.SubElement(package, "smd", name=pad, x=str(int(px)-14), y="0", dx="1", dy="1.2", layer="1")
        ET.SubElement(sheet.find(f"nets/net[@name='{net}']/segment"), "wire",
                      x1=x, x2=x, y1="0", y2="10", layer="91")
        ET.SubElement(board.find(f".//signal[@name='{net}']"), "wire",
                      x1=px, x2=px, y1="12", y2="18", layer="1", width="0.15")
    sch.find(".//libraries").append(lib)
    sch.find(".//parts").extend(schematic.find(".//parts"))
    sch.find(".//sheets").insert(0, sheet)
    brd.find(".//elements").extend(board.find(".//elements"))
    brd.find(".//signals").extend(board.find(".//signals"))
    return doc


def damaged(original):
    doc = deepcopy(original)
    blind._delete(doc, "C1")
    doc["sch"].find(".//part[@name='R1']").set("value", "47k")
    doc["brd"].find(".//element[@name='R1']").set("value", "47k")
    signal = doc["brd"].find(".//signal[@name='X']")
    signal.remove(signal.find("contactref[@element='R2']"))
    return blind._serialize(doc)


def through_hole(doc):
    """Use a radial two-lead package while keeping both nets and lands fixed."""
    sch, brd = doc["sch"], doc["brd"]
    sch.find(".//deviceset[@name='C']/devices/device").set("package", "C-TH")
    brd.find(".//element[@name='C1']").set("package", "C-TH")
    pkg = brd.find(".//package[@name='0603']")
    pkg.set("name", "C-TH")
    for pad in pkg.findall("smd"):
        pad.tag = "pad"
        for attr in ("layer", "dx", "dy"):
            del pad.attrib[attr]
        pad.attrib.update(drill="0.4", diameter="0.8")


@pytest.mark.parametrize("drilled", [False, True], ids=["smd", "plated"])
def test_template_free_triple(tmp_path, drilled):
    doc = intact()
    raw = BOM
    if drilled:
        through_hole(doc)
        raw = raw.replace(b"0603", b"C-TH")
    gold = blind._serialize(doc)
    labels = classes(doc)["C1"]
    assert labels["templateFree"] and labels["noPeer"] and labels["noPackage"]
    assert labels["freeThrough"] is drilled
    assert set(blind.eligible(gold)) == {"R1", "R2", "C1"}
    damaged_pair = damaged(doc)
    assert not grade.eq.assess(gold, damaged_pair, SITES)["equivalent"]
    before = repair.gate.snapshot(tmp_path/"input", damaged_pair)
    work = tmp_path/"run"
    # No clean diagram, labels, fault names, positions or prior version reach the solver.
    seals = repair.cycle(work, before, raw, {})
    assert repair.confirm(work, before, raw, {}) == seals
    assert before == damaged_pair == repair.read(tmp_path/"input")
    old = repair.obj(work/"A"/"audit.json")
    assert not old["written"] and not (work/"A"/"accepted").exists()
    assert old["edits"] == ["open:R2.1", "common:R1"]
    assert old["journal"][-1]["kept"] is False
    assert repair.read(work/"A"/"preview") == repair.read(work/"baseline"/"values")

    folder = work/"C"
    report = repair.obj(folder/"audit.json")
    assert report["written"] and not report["reasons"] and not report["additional"]
    assert set(report["sites"]) == set(SITES)
    assert report["edits"] == ["open:R2.1", "common:R1", "lost:C1"]
    assert all(entry["kept"] for entry in report["journal"])
    geometry = report["journal"][-1]["geometry"]
    assert geometry["strict"] and geometry["unusedModel"] and geometry["drilled"] is drilled
    assert not geometry["usedPlacement"] and geometry["sheetCandidates"] == [2]
    accepted = repair.read(folder/"accepted")
    assert accepted == repair.read(folder/"preview") == repair.read(work/"candidate"/"geometry")

    # Grade only after rereading the accepted copy. Require the primary endpoint,
    # including the full-board comparison and the three separately localized edits.
    result = grade.score(folder, gold, blind._view(doc)[0], doc, grade.inventory(doc), SITES, {})
    assert result["strict"] and result["correct"] and result["ok"]
    assert result["gap"]["both"] and set(result["hits"]) == set(SITES)
    assert result["sheet"] == result["sheetCount"] == 2
    assert result["missingProcurement"] == 0 and result["simulation"] == "none"
    assert grade.eq.assess(gold, accepted, SITES)["equivalent"]

    altered = blind._parse(accepted)
    altered["brd"].find(".//element[@name='U1']").set("x", "0.5")
    assert not grade.eq.assess(gold, blind._serialize(altered), SITES)["equivalent"]
