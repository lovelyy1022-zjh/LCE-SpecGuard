"""Synthetic calibrations. No held-out source or reconstructed answer required."""
from pathlib import Path
from xml.etree import ElementTree as ET
import sys
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from advance09.assembly import placement as p


def frame(side="front", faults=(), scale=1, angle=90, count=6):
    brd, sch = ET.Element("eagle"), ET.Element("eagle")
    elements, parts = ET.SubElement(brd, "elements"), ET.SubElement(sch, "parts")
    rows = []
    for n, (x, y) in enumerate([(1, 2), (4, 2), (4, 7), (1, 7), (5, 11), (-3, 5)][:count]):
        ref = "R" + str(n+1)
        actual = angle if side == "front" else -angle
        sx, sy = p._spin(x, y, angle)
        ET.SubElement(parts, "part", name=ref, value="4k7")
        ET.SubElement(elements, "element", name=ref, package="R0603", value="4k7",
                      rot=("R" if side == "front" else "MR") + str(actual % 360),
                      x=str(round(sx + 20 + (2 if n in faults else 0), 6)), y=str(round(sy - 7, 6)))
        rows.append(f"{ref}\t{x*scale:.4f}\t{y*scale:.4f}\t0\t4k7\tR0603")
    rows.append("C5\t7\t3\t90\t1uF 16V\tC0603")
    return {side: "\n".join(rows).encode()}, dict(sch=ET.tostring(sch), brd=ET.tostring(brd))


@pytest.mark.parametrize("side", ["front", "back"])
@pytest.mark.parametrize("angle", [0, 90, 180, 281, 31.5])
def test_rigid(side, angle):
    sides, pair = frame(side, angle=angle)
    result = p.register(sides, pair)
    target = result["C5"]
    assert target["anchors"] == 6 and target["strong"] and target["unit"] == "mm"
    assert target["rotation"] == (90 + (angle if side == "front" else -angle)) % 360
    dx, dy = p._spin(7, 3, angle)
    assert abs(target["x"] - (dx + 20)) < 1e-5 and abs(target["y"] - (dy - 7)) < 1e-5
    assert target["q"] == 1_000_000 and target["voltage"] == 16
    assert result["R1"]["anchors"] == 5 and result["R1"]["strong"]


def test_only_a_disputed_landmark_is_weak():
    sides, pair = frame(faults={0})
    rows = p.register(sides, pair)
    assert not rows["R1"]["strong"] and rows["R1"]["localConflict"]
    assert rows["C5"]["strong"] and rows["C5"]["conflicts"] == 1 and rows["C5"]["anchors"] == 5
    rows = p.register(*frame(faults={0, 1}))
    assert not rows["C5"]["strong"] and rows["C5"]["unit"] is None


def test_scale_wrong_face_and_small_frame():
    assert not p.register(*frame(scale=25.4))["C5"]["strong"]
    sides, pair = frame()
    assert not p.register(dict(back=sides["front"]), pair)["C5"]["strong"]
    rows = p.register(*frame(count=3))
    assert rows["C5"]["strong"] and not rows["R1"]["strong"]
    assert not p.register(*frame(count=2))["C5"]["strong"]


def test_no_confirmation_from_reference_itself():
    sides, pair = frame(count=4)
    changed = sides["front"].replace(b"R2\t4", b"R2\t14")
    assert not p.register({"front": changed}, pair)["R2"]["strong"]
    assert not p.register({"front": changed}, pair)["C5"]["strong"]
    assert p.register({}, {}) == {}
    with pytest.raises(ValueError):
        p.register(dict(front=changed, back=changed), pair)
    with pytest.raises(ValueError):
        p.load(changed, unit="inches")
