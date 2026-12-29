"""Synthetic cases. No frozen boards, answers or remote model access."""
import sys
from pathlib import Path
from xml.etree import ElementTree as ET
import json
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import advance_repair as ar
import passport
import simulation
import factor_orders as audit
from advance09.assembly import bom
from test_staged import drawn, BILL


def annotated():
    roots = passport.anchors.parse_pair(drawn(False))
    device = roots["sch"].find(".//device")
    tech = ET.SubElement(ET.SubElement(device, "technologies"), "technology", name="")
    values = dict(SPICEPREFIX="R", SPICEMODEL="NONE")
    for name, value in values.items():
        ET.SubElement(tech, "attribute", name=name, value=value, constant="no")
    return ar.gate.serial(roots), dict(attrs=values, dnp=False, conflicts=[])


def test_default_is_not_evidence():
    pair, item = annotated()
    for overrides in ({"attrs": {}}, {"dnp": True}, {"conflicts": ["conflict"]},
                      {"attrs": {"SPICEPREFIX": "R", "SPICEMODEL": "X"}}):
        after, status = simulation.restore(pair, "R1", dict(item, **overrides))
        assert status == "unconfirmed" and after == pair


def test_simulation_roundtrip():
    pair, item = annotated()
    after, status = simulation.restore(pair, "R1", item)
    assert status == "semantic" and simulation.validate(pair, after, "R1", item)
    assert after["sch"] == pair["sch"]
    assert not simulation.validate(pair, dict(after, brd=after["brd"].replace(b'off', b'on')), "R1", item)
    assert not simulation.validate(pair, dict(after, brd=after["brd"].replace(b'10k', b'8k')), "R1", item)
    assert simulation.restore(after, "R1", item) == (after, "occupied")


def test_recheck_unchanged_literal(tmp_path):
    data = drawn(True, "2k", "200E")
    bill = BILL.replace(b"10k", b"200E")
    path = tmp_path/"check"
    ar.cycle(path, data, bill, {})
    old, new = [ar.obj(path/k/"audit.json") for k in ("A", "C")]
    assert not old["written"] and "unreadable" in old["reasons"]
    assert new["written"] and new["edits"] == ["open:R2.1"]
    assert new["final"]["literal"] == {"R2": "literal"}
    original = ar.read(path/"C"/"accepted")
    assert ET.tostring(ET.fromstring(original["sch"])) == ET.tostring(ET.fromstring(data["sch"]))
    assert b"200E" in original["brd"]
    (path/"C"/"accepted"/"board.sch").write_bytes(b"broken")
    with pytest.raises(ValueError, match="changed outcome"):
        ar.confirm(path, data, bill, {})


def test_rated_no_silent_voltage_change():
    raw = b"Qty,Value,Package,Parts\n1,\"10uF, 16V\",0603,C4\n"
    offer = bom.load(raw)["C4"]
    part = ET.Element("part", value="10uF, 16V")
    elem = ET.Element("element", value="10uF, 16V", package="0603")
    row = dict(barriers=[], isolated=False, evidence={"bom": 1e7})
    pads = {"1": "GND", "2": "OUT"}
    assert passport.exact_text("C4", row, offer, part, elem, pads) == "rated"
    assert not passport.exact_text("C4", row, dict(offer, voltage=6), part, elem, pads)
    elem.set("value", "10uF, 25V")
    assert not passport.exact_text("C4", row, offer, part, elem, pads)


def test_trimmer_three_contacts():
    name = "TT-10GL"
    p = ET.Element("part", value=name)
    e = ET.Element("element", value=name, package=name)
    bill = bom.load(b"Qty,Value,Device,Package,Parts,Description\n1,TT-10GL,TT-10GLSMD,TT-10GL,R7,trimmer\n")["R7"]
    row = dict(barriers=[], isolated=False, evidence={})
    pads = {"1": "A", "2": "B", "3": "GND"}
    assert passport.exact_text("R7", row, bill, p, e, pads) == "trimmer"
    assert not passport.exact_text("R7", row, bill, p, e, {"1":"A","3":"B"})
    assert not passport.exact_text("R7", row, bill, p, e, dict.fromkeys(pads,"X"))
    assert not passport.exact_text("R7", row, dict(bill, trimmer="OTHER"), p, e, pads)


def test_only_one_shuffle_axis():
    rows = [[r, "1k", "1k", "R", "0603", ["1", "X", ["X"]]] for r in ("R1", "R2", "R3")]
    content = json.dumps(dict(passives=rows, spans=[], devices=[]))
    raw = json.dumps(dict(messages=[dict(content=audit.chain.AUDIT), dict(content=content)])).encode()
    outputs = audit.experiment(raw)
    assert outputs["base"][1] == outputs["labels"][1] != outputs["rows"][1]
    assert outputs["base"][2] == outputs["rows"][2] != outputs["labels"][2]
    assert len({r[0] for r in outputs.values()}) == 4
    replies = {}
    for wire, order, codes in outputs.values():
        replies[audit.sha(wire)] = dict(answer=dict(votes=[codes.index("clear") for ref in order]))
    assert all(k["stable"] == 3 for k in audit.tally({"id":outputs}, replies).values())
    replies[audit.sha(outputs["rows"][0])]["answer"] = None
    scores = audit.tally({"id":outputs}, replies)
    assert not scores["base-rows"]["valid"] and scores["base-labels"]["valid"]


def test_hidden_coordinates_are_secondary_only(monkeypatch):
    import advance_grade
    pair, item = annotated()
    restored, _ = simulation.restore(pair, "R1", item)
    other = dict(restored, brd=restored["brd"].replace(b'x="0" y="2" layer="27"', b'x="1.2" y="3.4" layer="27"'))
    assert other != restored
    # In this small XML example, inspect the exact normalized byte pairs sent to the existing grader.
    def compare(left, right, sites):
        return {"equivalent": left == right}
    monkeypatch.setattr(advance_grade.eq, "assess", compare)
    assert advance_grade.normalized(restored, other, ["lost:R1"])
    assert not advance_grade.normalized(restored, pair, ["lost:R1"])
    for old, new in [(b"off", b"on"), (b"NONE", b"OTHER"), (b'layer="27"', b'layer="21"'),
                     (b'value="10k"', b'value="22k"')]:
        bad = dict(other, brd=other["brd"].replace(old, new))
        assert not advance_grade.normalized(restored, bad, ["lost:R1"])
