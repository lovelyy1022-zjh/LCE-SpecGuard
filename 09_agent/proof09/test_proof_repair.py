"""Synthetic unrestricted tests. Exercises the same transaction path as held-out boards."""
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import proof_repair as repair
from proof_delta import conserved
from test_synthetic_triple import intact, through_hole, damaged, blind, BOM, SITES
from test_staged import drawn, BILL


@pytest.mark.parametrize("drilled", (False, True))
def test_three_distinct_repairs(tmp_path, drilled):
    doc, raw = intact(), BOM
    if drilled:
        through_hole(doc)
        raw = BOM.replace(b"0603", b"C-TH")
    pair = damaged(doc)
    dest = tmp_path/"stages"
    seals = repair.cycle(dest, pair, raw, {})
    assert repair.confirm(dest, pair, raw, {}) == seals
    assert set(seals) == set("ABC")
    log = repair.obj(dest/"C"/"audit.json")
    assert log["written"] and log["edits"] == list(reversed(SITES))
    assert [a["remaining"] for a in log["iterations"]] == [1, 0]
    assert log["originalPopulation"] == {"C1": [0, 0]} and not log["remainingPopulation"]
    candidate = repair.read(dest/"C"/"accepted")
    assert conserved(pair, candidate, log["edits"])
    from reblind09 import equivalence
    assert equivalence.assess(blind._serialize(doc), candidate, SITES)["equivalent"]
    with pytest.raises(ValueError):
        repair.confirm(dest, pair, raw + b"\n", {})
    (dest/"candidate"/"edit-0"/"board.brd").write_bytes(b"changed")
    with pytest.raises(ValueError, match="checkpoint"):
        repair.confirm(dest, pair, raw, {})


@pytest.mark.parametrize("change", ("extra", "pad", "gate", "label", "missing", "side", "action"))
def test_inverse_is_scoped(tmp_path, change):
    pair = damaged(intact())
    dest = tmp_path/"review"
    repair.cycle(dest, pair, BOM, {}, baseline=False)
    log = repair.obj(dest/"C"/"audit.json")
    doc = blind._parse(repair.read(dest/"C"/"preview"))
    if change == "extra":
        ET.SubElement(doc["sch"].find(".//sheets"), "sheet")
    elif change == "pad":
        doc["brd"].find(".//contactref[@element='C1']").set("pad", "8")
    elif change == "gate":
        doc["sch"].find(".//pinref[@part='C1']").set("gate", "2")
    elif change == "label":
        doc["sch"].find(".//part[@name='R2']").set("value", "1M")
    elif change == "missing":
        log["edits"].pop()
    elif change == "side":
        doc["brd"].find(".//element[@name='R1']").set("rot", "MR90")
    elif change == "action":
        log["edits"].append(log["edits"][0])
    assert not conserved(pair, blind._serialize(doc), log["edits"])


def test_proposal_isolated(tmp_path, monkeypatch):
    pair = damaged(intact())
    dest = tmp_path/"failed"
    monkeypatch.setattr(repair.engine, "propose", lambda *args: (None, dict(reason="ambiguous")))
    repair.cycle(dest, pair, BOM, {}, baseline=False)
    log = repair.obj(dest/"C"/"audit.json")
    assert not log["written"] and "rollback" in log["reasons"]
    assert log["edits"] == ["open:R2.1", "common:R1"]
    assert log["remainingPopulation"] == {"C1": [0, 0]}
    assert repair.read(dest/"C"/"preview") == repair.read(dest/"candidate"/"edit-0")
    assert not (dest/"C"/"accepted").exists()


def test_no_edits(tmp_path):
    pair = drawn(False, "2k", "10k")
    dest = tmp_path/"clean"
    repair.cycle(dest, pair, BILL, {})
    assert not repair.obj(dest/"C"/"audit.json")["edits"]
    assert not (dest/"C"/"accepted").exists()
    with pytest.raises(FileExistsError):
        repair.cycle(dest, pair, BILL, {})


def test_delta_gate(tmp_path, monkeypatch):
    monkeypatch.setattr(repair, "conserved", lambda *args: False)
    dest = tmp_path/"failed"
    repair.cycle(dest, damaged(intact()), BOM, {}, baseline=False)
    log = repair.obj(dest/"C"/"audit.json")
    assert not log["written"] and log["preview"] and not log["remainingPopulation"]
    assert not log["conservation"] and "unselected XML or invalid mapping" in log["reasons"]


import proof_annotations as annotations
from test_iterate_flow import rail_setup


def isolated_pin():
    doc, p, e, _, _ = rail_setup()
    sch = doc["sch"].find("schematic")
    sch.remove(sch.find("sheets"))
    for n in sch.iter():
        for k,v in n.attrib.items():
            if v == "VDD":
                n.set(k, "VBUS")
    signals = ET.SubElement(doc["brd"].find("board"), "signals")
    net = ET.SubElement(signals, "signal", name="VBUS")
    ET.SubElement(net, "contactref", element="IC3", pad="14")
    urn = "urn:adsk.eagle:library:444"
    for root in doc.values():
        root.find(".//library").set("urn", urn)
    p["IC3"].set("library", urn)
    for node in (p["IC3"], e["IC3"]):
        node.set("library_urn", urn)
    return doc, p["IC3"], e["IC3"], "14", "VBUS"


@pytest.mark.parametrize("drift", ("copper","contact","alias","role","override","device","name"))
def test_unrouted_annotation(drift):
    args = isolated_pin()
    doc, p, e, pad, net = args
    assert annotations.isolated(*args)
    if drift == "copper":
        ET.SubElement(doc["brd"].find(".//signal"), "polygon")
    elif drift == "contact":
        ET.SubElement(doc["brd"].find(".//signal"), "contactref", element="U4", pad="1")
    elif drift == "alias":
        p.set("library_urn", "urn:adsk.eagle:library:555")
    elif drift == "role":
        doc["sch"].find(".//pin").set("direction","in")
    elif drift == "override":
        ET.SubElement(doc["sch"], "net", name="VBUS")
    elif drift == "device":
        doc["sch"].find(".//device").set("package","OTHER")
    elif drift == "name":
        p.set("library","SOME_ALIAS")
    assert not annotations.isolated(*args)


def test_non_circular_supply_witnesses():
    doc, parts, elements, expected, actual = rail_setup()
    pins = [["IC3","14","VDD"]]
    assert annotations.witnesses(doc, expected, actual, pins, set()) is None
    for pad in ("1", "2"):
        expected["C3",pad] = "VDD"
        actual["C3",pad] = [("VDD",None)]
    assert annotations.witnesses(doc, expected, actual, pins, set())
    for exclude in ({"C2"}, {"C3"}, {"IC3"}):
        assert annotations.witnesses(doc, expected, actual, pins, exclude) is None
    actual["C2","1"].append(("VSS",None))
    assert annotations.witnesses(doc, expected, actual, pins, set()) is None

@pytest.mark.parametrize("same", [True, False])
def test_unrelated_break_does_not_create_a_witness(monkeypatch, same):
    doc, p, e, pad, net = isolated_pin()
    other = "IC3" if same else "R9"
    raw = dict(bad=sorted({"IC3",other}), holds=["pin disagreement"], implicit=[])
    monkeypatch.setattr(annotations, "manufacturing_audit", lambda *_: raw)
    a = annotations.rails.anchors
    monkeypatch.setattr(a, "parse_pair", lambda _: doc)
    monkeypatch.setattr(a, "electrical_data", lambda d: d)
    monkeypatch.setattr(a, "connectivity", lambda _: (
        {"IC3":p}, {"IC3":e}, {}, {(other,"1"):"X"}, {("IC3",pad):[(net,None)]}, None))
    result = annotations.audit({}, {})
    assert result["bad"] == [other] and "pin disagreement" in result["holds"]
    assert result["annotations"] == ([] if same else [["IC3",pad,net]])


@pytest.mark.parametrize("field,value", [("sheet", 1), ("package", "1210"), ("board", (2.1,7)),
                                          ("placement","MR0"), ("schematic",(5,2.001)),
                                          ("symbolRotation","R180")])
def test_pose_diagnostics_only(field, value):
    from proof_grade import pose_hit
    doc = intact()
    instance = next(n for n in doc["sch"].findall(".//instance") if n.get("part")=="C1")
    page = next(i for i,s in enumerate(doc["sch"].findall(".//sheet"),1)
                if instance in s.findall("instances/instance"))
    pose = dict(sheet=page, package="0603", schematic=[5,2], board=[2,7], symbolRotation="R0", placement="R0")
    if field == "sheet":
        value = page+1
    wrong = dict(pose, **{field:value})
    assert not pose_hit(doc, "C1", [wrong])
    assert pose_hit(doc, "C1", [wrong, pose])
    assert not pose_hit(doc, "C3", [pose])


def test_binding_and_new_copy(tmp_path):
    source = tmp_path/"design"
    raw = damaged(intact())
    repair.gate.snapshot(source,raw)
    bom = tmp_path/"bill.txt"
    bom.write_bytes(BOM)
    binding = tmp_path/"binding.json"
    repair.save(binding,dict(revision="v1",files=repair.stamp(raw),assembly=repair.sha(BOM)))
    out = tmp_path/"review"
    result = repair.review(source,bom,out,binding)
    assert result["acceptedCopy"] and not result["productionRelease"]
    assert raw == repair.read(source)
    with pytest.raises(ValueError, match="separate output"):
        repair.review(source,bom,source/"x",binding)
    bom.write_bytes(BOM+b"\n")
    with pytest.raises(ValueError, match="input binding"):
        repair.review(source,bom,tmp_path/"second",binding)
    assert not (tmp_path/"second").exists()
