"""End-to-end controls for the copy-only CLI, binding, hidden text, and the release veto."""
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_synthetic_triple import intact, damaged, blind, repair, grade, BOM, SITES


def test_cli_binding_and_no_overwrite(tmp_path):
    pair = damaged(intact())
    src = tmp_path/"in"
    repair.gate.snapshot(src, pair)
    csv, out, link = [tmp_path/k for k in ("bill.csv", "out", "binding.json")]
    csv.write_bytes(BOM)
    binding = dict(revision="synthetic-1", files=repair.stamp(pair), assembly=repair.sha(BOM))
    repair.save(link, binding)
    assert repair.review(src, csv, out, link)["acceptedCopy"]
    assert not (out/"A").exists() and not (out/"B").exists()
    copy = repair.read(out/"C"/"accepted")
    with pytest.raises(ValueError):
        repair.review(src, csv, out, link)
    with pytest.raises(ValueError):
        repair.review(src, csv, src/"overwrite", link)
    csv.write_bytes(BOM.replace(b"10k", b"11k"))
    with pytest.raises(ValueError, match="wrong input binding"):
        repair.review(src, csv, tmp_path/"wrong", link)
    assert not (tmp_path/"wrong").exists() and not (src/"overwrite").exists()
    assert repair.read(src) == pair and repair.read(out/"C"/"accepted") == copy


def test_hidden_text_requires_manual_check(tmp_path):
    # Values are fully corroborated, historical label position is intentionally unobserved.
    doc = intact()
    dev = doc["sch"].find(".//deviceset[@name='C']/devices/device")
    tec = ET.SubElement(ET.SubElement(dev, "technologies"), "technology", name="")
    cap = doc["brd"].find(".//element[@name='C1']")
    for name, value in (("SPICEMODEL", "NONE"), ("SPICEPREFIX", "C")):
        ET.SubElement(tec, "attribute", name=name, value=value, constant="no")
        ET.SubElement(cap, "attribute", name=name, value=value, x="4.2", y="7.5",
                      layer="27", size="1.778", display="off")
    gold = blind._serialize(doc)
    raw = (b"Qty,Value,Parts,Package,SPICEPREFIX,SPICEMODEL\n"
           b"1,100nF,C1,0603,C,NONE\n1,2k,R1,0805,,\n1,10k,R2,0805,,\n")
    before = damaged(doc)
    folder = tmp_path/"review"
    repair.cycle(folder, before, raw, {})
    strict = repair.obj(folder/"C"/"audit.json")
    assert strict["preview"] and strict["simulation"] == "semantic"
    assert "unverified hidden text pose" in strict["reasons"]
    assert not strict["written"] and not (folder/"C"/"accepted").exists()
    preview = repair.read(folder/"C"/"preview")
    assert not grade.eq.assess(gold, preview, SITES)["equivalent"]
    assert grade.normalized(gold, preview, SITES)
    assert not grade.normalized(gold, dict(preview, brd=preview["brd"].replace(b"NONE", b"BAD")), SITES)
    tampered = folder/"candidate"/"simulation"/"board.brd"
    tampered.write_bytes(tampered.read_bytes().replace(b"NONE", b"X"))
    with pytest.raises(ValueError, match="damaged simulation checkpoint"):
        repair.confirm(folder, before, raw, {})


def test_rotation_requires_independent_anchors():
    from align_advance09 import align
    from test_advance_flow import annotated
    import simulation
    roots, item = annotated()
    doc = blind._parse(roots)
    doc["brd"].find(".//element[@name='R1']").set("rot", "R90")
    elements = doc["brd"].find(".//elements")

    def candidate():
        return simulation.restore(repair.gate.serial(doc), "R1", item)[0]

    for num, angle in enumerate(("R0", "MR90", "R180")):
        node = ET.SubElement(elements, "element", name="X"+str(num), rot=angle)
        marker = ET.SubElement(node, "attribute", name="POPULARITY", display="off", rot=angle)
        if num < 2:
            with pytest.raises(ValueError, match="insufficient anchors"):
                align(candidate(), "R1")
    data, info = align(candidate(), "R1")
    assert info["anchorCount"] == 3 and not info["accepted"] and not info["xyVerified"]
    nodes = blind._parse(data)["brd"].findall(".//element[@name='R1']/attribute")
    assert len(nodes) == 2 and all(n.get("rot") == "R90" for n in nodes)
    marker.set("rot", "R0")
    with pytest.raises(ValueError, match="inconsistent"):
        align(candidate(), "R1")
