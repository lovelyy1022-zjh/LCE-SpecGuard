"""Synthetic controls. No study data is needed."""
from pathlib import Path
import sys
from xml.etree import ElementTree as ET
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import iterate_repair as repair
import rail_audit as rails
from test_synthetic_triple import intact, through_hole, damaged, blind, BOM, SITES
from test_power_review import example
from test_staged import drawn, BILL


def rail_setup():
    doc, part, element = example()
    doc["brd"] = ET.fromstring("""<eagle><board><libraries><library name="L">
        <packages><package name="DIP"><pad name="14"/></package></packages></library>
        </libraries></board></eagle>""")
    return (doc, {"IC3": part}, {"IC3": element}, {("C2", "1"): "VDD"},
            {("C2", "1"): [("VDD", None)], ("IC3", "14"): [("VDD", None)]})


def test_inferred_supply_and_clearance():
    args = rail_setup()
    assert rails.inferred(*args) == {("IC3", "14"): "VDD"}
    args[-1][("C2", "1")] = []
    assert not rails.inferred(*args)


@pytest.mark.parametrize("bad", ("status", "pin", "short", "drift", "unknown-package", "hierarchy", "pad"))
def test_implicit_negatives(bad):
    doc, p, e, expected, actual = rail_setup()
    if bad == "status":
        for n in doc["sch"].iter():
            for k,v in n.attrib.items():
                if v == "VDD":
                    n.set(k, "PGOOD")
        expected[("C2", "1")] = "PGOOD"
        for key in actual:
            actual[key] = [("PGOOD", None)]
    elif bad == "pin":
        doc["sch"].find(".//pin").set("direction", "in")
    elif bad == "short":
        actual[("IC3","14")].append(("VSS", None))
    elif bad == "drift":
        e["IC3"].set("library_urn", "OTHER")
    elif bad == "hierarchy":
        ET.SubElement(ET.SubElement(doc["sch"], "modules"), "module")
    elif bad == "pad":
        doc["brd"].find(".//pad").set("name", "12")
    else:
        doc["brd"].find(".//package").set("name", "QFN")
    assert not rails.inferred(doc, p, e, expected, actual)


def test_package_suffix():
    def read(text):
        raw = ("Qty,Value,Package,Parts\n1,"+text+",0603,C3\n").encode()
        return rails.load(raw)["C3"]
    assert read("10nF 0603")["q"] == 10000
    for text in ["10nF 0805", "10nF R0603", "10nF 25V 0603"]:
        assert not read(text).get("separatePackage")


def test_library_override_requires_editable():
    d, p, e, _, _ = rail_setup()
    ds = d["sch"].find(".//deviceset")
    signature = ("C", "L", None, "chip", "", "", "L", "DIP")
    assert not rails.editable(d, signature)
    ds.attrib.update(prefix="C", uservalue="yes")
    assert rails.editable(d, signature)
    ET.SubElement(ds.find(".//device"), "attribute", name="MPN", value="reserved")
    assert not rails.editable(d, signature)


@pytest.mark.parametrize("plated", (False, True))
def test_triple(tmp_path, plated):
    doc, raw = intact(), BOM
    if plated:
        through_hole(doc)
        raw = raw.replace(b"0603", b"C-TH")
    pair = damaged(doc)
    out = tmp_path/"run"
    seals = repair.cycle(out, pair, raw, {})
    assert repair.confirm(out, pair, raw, {}) == seals
    c = repair.obj(out/"C"/"audit.json")
    assert c["written"] and c["edits"] == list(reversed(SITES))
    assert [a["remaining"] for a in c["iterations"]] == [1, 0]
    assert repair.read(out/"C"/"accepted") == repair.read(out/"C"/"preview")
    import iterate_grade as grade
    assert grade.eq.assess(blind._serialize(doc), repair.read(out/"C"/"accepted"), SITES)["equivalent"]
    with pytest.raises(ValueError):
        repair.confirm(out, pair, raw+b"\n", {})
    (out/"candidate"/"edit-0"/"board.brd").write_bytes(b"stale")
    with pytest.raises(ValueError, match="checkpoint"):
        repair.confirm(out, pair, raw, {})


def test_partial_rollback(tmp_path, monkeypatch):
    from iterate09.rebuild import joint
    pair = damaged(intact())
    monkeypatch.setattr(joint, "propose", lambda *args: (None, dict(reason="ambiguous")))
    out = tmp_path/"rollback"
    repair.cycle(out, pair, BOM, {}, baseline=False)
    log = repair.obj(out/"C"/"audit.json")
    assert not log["written"] and "rollback" in log["reasons"]
    assert log["edits"] == ["open:R2.1", "common:R1"]
    assert repair.read(out/"C"/"preview") == repair.read(out/"candidate"/"edit-0")
    assert not (out/"C"/"accepted").exists()


def test_clean_input_left_alone(tmp_path):
    pair = drawn(False, "2k", "10k")
    root = tmp_path/"clean"
    repair.cycle(root, pair, BILL, {})
    assert not repair.obj(root/"C"/"audit.json")["edits"]
    assert not (root/"C"/"accepted").exists()


def test_unrouted_annotation_never_proves_a_physical_net():
    doc, p, e, expected, actual = rail_setup()
    sch = doc["sch"].find("schematic")
    sch.remove(sch.find("sheets"))
    signals = ET.SubElement(doc["brd"].find("board"), "signals")
    net = ET.SubElement(signals, "signal", name="VDD")
    ET.SubElement(net, "contactref", element="IC3", pad="14")
    actual.pop(("C2", "1"))
    assert rails.inferred(doc, p, e, {}, actual) == {("IC3", "14"): "VDD"}
    for tag in ("polygon", "wire", "via", "contactref"):
        extra = ET.SubElement(net, tag)
        assert not rails.inferred(doc, p, e, {}, actual)
        net.remove(extra)
    net.set("name", "PGOOD")
    assert not rails.inferred(doc, p, e, {}, actual)
