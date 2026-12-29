"""Synthetic CAM landmarks independent of any blind source."""
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import placement as p


def fixture(side="front", n=4, linear=False):
    board, sch = ET.Element("eagle"), ET.Element("eagle")
    elements = ET.SubElement(board, "elements")
    parts = ET.SubElement(sch, "parts")
    prefix = "M" if side == "back" else ""
    entries = []
    for i, (x, y) in enumerate([(0, 0), (5, 0), (10, 5), (15, 10), (20, 11)][:n], start=1):
        if linear:
            y = 0
        tag = "R" + str(i)
        label = "4k7"
        ET.SubElement(elements, "element", name=tag, value=label, package="R0603",
                      x=str(x), y=str(y), rot=f"{prefix}R90")
        ET.SubElement(parts, "part", name=tag, value=label)
        entries.append(f"{tag}\t{x:.2f}\t{y:.2f}\t90.00\t{label}\tR0603")
    entries.append("C5\t2.50\t15.50\t-90.00\t0.1µF\tC0603")
    return {"brd": ET.tostring(board), "sch": ET.tostring(sch)}, "\r\n".join(entries).encode()


@pytest.mark.parametrize("side", ["front", "back"])
def test_absolute_confirmation_and_unseen_target(side):
    pair, raw = fixture(side, n=3)
    assert not p.load(raw, side=side)["C5"]["strong"]
    rows = p.register({side: raw}, pair)
    assert all(not rows[key]["strong"] for key in ("R1", "R2", "R3"))
    row = rows["C5"]
    assert row["unit"] == "mm" and row["strong"] and row["side"] == side
    assert row["anchors"] == 3 and row["rotation"] == 270
    assert row["q"] == 100000 and row["package"] == "C0603"
    assert row["x"] == 2.5 and row["y"] == 15.5


def test_weak_inputs():
    assert p.register({}, {}) == p.register(None, {}) == {}
    assert p.load(b"") == p.load(None) == {}
    pair, raw = fixture(n=3)
    assert not p.register({"back": raw}, pair)["C5"]["strong"]
    for bad in [raw.replace(b"\t5.00", b"\t0.20"),
                raw.replace(b"\t90.00", b"\t-90.00"),
                raw.replace(b"\tR0603", b"\tR0402", 1),
                raw.replace(b"4k7", b"4k0", 1)]:
        candidate = p.register({"front": bad}, pair)["C5"]
        assert candidate["unit"] is None and not candidate["strong"]
    with pytest.raises(ValueError):
        p.load(raw, unit="inch")
    with pytest.raises(ValueError):
        p.register({"front": raw, "back": raw}, pair)
    with pytest.raises(ValueError):
        p.register({"unknown": raw}, pair)


def test_independence_and_spread():
    pair, raw = fixture(linear=True)
    assert not p.register({"front": raw}, pair)["C5"]["strong"]
    pair, raw = fixture(n=5)
    raw = raw.replace(b"\t", b", ").replace(b"4k7", b"2k7", 1)
    row = p.register({"front": raw}, pair)["R1"]
    assert row["strong"] and row["q"] == 2700 and row["anchors"] == 4
    pair, raw = fixture(n=3)
    raw = raw.replace(b"\t5.00", b"\t5.009").replace(b"\t90.00", b"\t90.09")
    assert p.register({"front": raw}, pair)["C5"]["strong"]


@pytest.mark.parametrize("bad", [
    b"C1,1,2,0,100nF,0603\nC1,3,4,90,100nF,0603",
    b"C1,1,2,0,100nF,0603\nC2,1,2,90,100nF,0603",
    b"C1,1in,2,0,100nF,0603", b"C1,NaN,2,0,100nF,0603",
    b"C1,1,2,inf,100nF,0603", b"C1,1,2,450,100nF,0603",
    b"panel1_C1,1,2,0,100nF,0603", b"R1_2,1,2,0,10K,0603",
    b"C1@2,1,2,0,100nF,0603", b"C1,1,2,0,100nF,0603,board2",
])
def test_corrupt_ambiguous_or_panelized(bad):
    with pytest.raises(ValueError):
        p.load(bad)


def test_mechanical_digits_never_register_and_excess_unmatched_rows_deactivate():
    pair, raw = fixture(n=3)
    raw += b"\n2\t1\t1\t0\tbolt\tM3"
    rows = p.register({"front": raw}, pair)
    assert rows["C5"]["strong"]
    assert not rows["2"]["strong"]
    assert not p.register({"front": raw + b"\nU9\t2\t3\t0\tU\tS"}, pair)["C5"]["strong"]
    with pytest.raises(ValueError):
        p.register({"front": raw}, dict(pair, brd=b"<eagle><board/><board/></eagle>"))
