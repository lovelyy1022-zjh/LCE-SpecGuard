"""Synthetic EAGLE-only controls. No holdout inputs or network requests."""
from copy import deepcopy
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from staged09.rebuild import bom_geometry as engine
from staged09.production import placement
from test_absence import example, raw


def declaration(**changes):
    return {"C37": dict({"q": 100000, "package": "0603", "mpn": "CL10B104KB8NNNL"}, **changes)}


def placed(doc, *, duplicate=True):
    if duplicate:
        for net, a, b in (("GND", "12.6", "14.1"), ("3V3", "11.4", "10")):
            sig = doc["brd"].find(f".//signal[@name='{net}']")
            ET.SubElement(sig, "wire", x1=a, x2=b, y1="7", y2="7", layer="1")
    for ext, parent, tag in (("sch", "parts", "part"), ("brd", "elements", "element")):
        group = doc[ext].find(".//"+parent)
        for n in group.findall(tag):
            n.set("value", n.get("name")+"-landmark")
        mark = deepcopy(group.find(tag))
        mark.attrib.update(name="U2", value="U2-landmark")
        if ext == "brd":
            mark.attrib.update(x="5", y="15")
        group.append(mark)
    ET.SubElement(doc["sch"].find(".//instances"), "instance", part="U2", gate="G", x="30", y="20")
    data = raw(doc)
    table = (b"U1,0,7,0,U1-landmark,ATMEGA328\nJ1,4.1,7,0,J1-landmark,USB_MICRO\n"
             b"U2,5,15,0,U2-landmark,ATMEGA328\nC37,2.005,7,0,100nF,0603\n")
    registered = placement.register({"front": table}, data)["C37"]
    assert registered["strong"] and registered["anchors"] == 3
    return data, registered


def test_nonconsecutive_reference_inverse_and_collateral(tmp_path):
    data, bom = raw(example()), declaration()
    old = dict(data)
    pair, info = engine.propose(data, bom)
    assert info["strict"] and info["unusedModel"] and not info["usedPlacement"]
    assert info["catalog"] and info["q"] == 100000 and info["ref"] == "C37"
    copy = engine.geo.gate.snapshot(tmp_path/"saved", pair)
    assert engine.verified(data, copy, bom) and engine.undo(data, copy, bom) == old == data
    for key, tag, attr in (("brd", "element", "x"), ("sch", "part", "value"),
                           ("sch", "wire", "x1"), ("brd", "contactref", "pad")):
        tree = ET.fromstring(copy[key])
        tree.find(".//"+tag).set(attr, "999")
        damaged = dict(copy, **{key: ET.tostring(tree)})
        assert not engine.verified(data, damaged, bom)
        with pytest.raises(ValueError):
            engine.undo(data, damaged, bom)
    assert not engine.propose(copy, bom)[0]
    assert not engine.propose(data, bom, "C1")[0]


def test_placement_registration_and_disambiguation():
    data, reg = placed(example())
    assert engine.propose(data, declaration())[1]["candidates"] == 2
    bom = declaration(placement=reg, q=None)
    result, info = engine.propose(data, bom)
    assert result and info["strict"] and info["usedPlacement"] and info["orientations"] == 1
    assert info["valueBasis"] == "registered placement"
    installed = ET.fromstring(result["brd"]).find(".//element[@name='C37']")
    assert (installed.get("x"), installed.get("y")) == ("2", "7")
    assert engine.undo(data, result, bom) == data


@pytest.mark.parametrize("edit", [
    {"x": 2.02}, {"rotation": 90}, {"rotation": 30}, {"q": 20000}, {"q": None},
    {"package": "0402"}, {"side": "back"}, {"unit": "in"}, {"strong": False},
    {"anchors": 2}, {"conflicts": 1}, {"y": float("nan")},
])
def test_placement_vetoes(edit):
    data, reg = placed(example(), duplicate=False)
    assert not engine.propose(data, declaration(placement=dict(reg, **edit)))[0]


@pytest.mark.parametrize("edit", [
    {"q": 20000}, {"mpn": "", "q": None}, {"package": "C0402"}, {"package": "R0603"},
    {"conflicts": ["duplicate"]}, {"dnp": True}, {"q": float("nan")}, {"q": 0},
])
def test_bom_vetoes(edit):
    assert not engine.propose(raw(example()), declaration(**edit))[0]


def test_no_placement_only_or_multiple_references():
    doc = example()
    doc["brd"].find(".//signal[@name='GND']/wire").set("x1", "2.65")
    data, reg = placed(doc, duplicate=False)
    assert not engine.propose(data, declaration(placement=reg))[0]
    before = raw(example())
    assert not engine.propose(before, dict(declaration(), C38=declaration()["C37"]), "C37")[0]
    assert not engine.propose(before, {})[0]


@pytest.mark.parametrize("error", ["mapping", "urn", "shape", "nominal", "hole", "symbol"])
def test_library_and_electrical_vetoes(error):
    doc = example()
    sch, brd = doc["sch"], doc["brd"]
    if error == "mapping":
        sch.find(".//connect").set("pad", "2")
    elif error == "urn":
        brd.find(".//library").set("urn", "other")
    elif error == "shape":
        brd.find(".//smd").set("x", "-0.9")
    elif error == "nominal":
        device = sch.find(".//device")
        tech = ET.SubElement(ET.SubElement(device, "technologies"), "technology", name="")
        ET.SubElement(tech, "attribute", name="VALUE", value="22pF")
    elif error == "hole":
        ET.SubElement(brd.find(".//signal"), "via", x="2.6", y="7", drill="0.3")
    else:
        sch.find(".//wire").set("x1", "2.2")
    assert not engine.propose(raw(doc), declaration())[0]

def test_foreign_copper_crossing_one_pad():
    doc = example()
    signal = doc["brd"].find(".//signal[@name='aux1']")
    ET.SubElement(signal, "wire", x1="1.4", x2="1.4", y1="4", y2="9", layer="1", width="0.12")
    assert not engine.propose(raw(doc), declaration())[0]


def test_unmanaged_library_collision_is_never_strict():
    doc = example()
    ET.SubElement(doc["sch"].find(".//libraries"), "library", name="passives", urn="managed")
    pair, info = engine.propose(raw(doc), declaration())
    assert not info["strict"] and (not pair or info["libraryAmbiguous"])


def test_through_hole_uses_both_copper_endpoints():
    doc = example()
    doc["sch"].find(".//device").set("package", "C-TH")
    pkg = doc["brd"].find(".//package")
    pkg.set("name", "C-TH")
    for pad in pkg.findall("smd"):
        pad.tag = "pad"
        for key in ("dx", "dy", "layer"):
            del pad.attrib[key]
        pad.attrib.update(drill="0.3", diameter="0.6")
    doc["brd"].find(".//signal[@name='GND']/wire").set("layer", "16")
    data = raw(doc)
    bill = declaration(package="C-TH", mpn="")
    pair, info = engine.propose(data, bill)
    assert info["drilled"] and info["strict"] and info["leaves"] == 2
    assert engine.undo(data, pair, bill) == data


def test_placement_back_face_and_direction():
    doc = example()
    for wire in doc["brd"].findall(".//signal/wire"):
        wire.set("layer", "16")
    data, reg = placed(doc, duplicate=False)
    reg.update(side="back", rotation=180)
    output, info = engine.propose(data, declaration(placement=reg))
    assert info["strict"] and info["usedPlacement"]
    installed = ET.fromstring(output["brd"]).find(".//element[@name='C37']")
    assert installed.get("rot") == "MR180"


def test_previous_assembly_exports():
    """Optional regression on public projects used in nominal09, never a fresh test."""
    import os
    from collections import Counter
    from hashlib import sha256
    import json
    from field09.blind import _delete, _parse, _serialize
    from reblind09.equivalence import assess
    from staged09.production import bom
    root = os.environ.get("STAGED09_REBUILD_NOMINAL_SOURCES")
    if not root:
        pytest.skip("historical design copies not supplied")
    manifest = json.loads((engine.AGENT/"nominal09"/"sources.json").read_bytes())
    tally = Counter()
    for project in manifest["projects"]:
        if not project.get("assembly"):
            continue
        folder = Path(root)/project["id"]
        data = {k: (folder/("board."+k)).read_bytes() for k in ("sch", "brd")}
        bill = (folder/"assembly.csv").read_bytes()
        assert sha256(bill).hexdigest() == project["assembly"]["sha256"]
        for k, source in data.items():
            assert sha256(source).hexdigest() == project["files"][k]["sha256"]
        table = bom.load(bill)
        assert not engine.propose(data, table)[0]
        tally["healthy"] += 1
        for ref, row in table.items():
            if not engine._MISSING.fullmatch(ref) or not row["q"]:
                continue
            doc = _parse(data)
            _delete(doc, ref)
            before = _serialize(doc)
            pair, info = engine.propose(before, table)
            tally["trials"] += 1
            tally[info["reason"]] += 1
            if pair:
                assert info["ref"] == ref
                assert engine.undo(before, pair, table) == before
                tally["inverted"] += 1
                tally["libraryAmbiguous"] += info["libraryAmbiguous"]
                verdict = assess(data, pair, ["lost:"+ref])
                tally["equivalent"] += verdict["equivalent"]
                if info["strict"]:
                    assert verdict["equivalent"]
                    tally["strict"] += 1
    print("nominal09 historical regression", dict(tally))
    assert tally["healthy"] == 2 and tally["trials"] == 23
