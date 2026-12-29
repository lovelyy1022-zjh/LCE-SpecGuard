"""Synthetic marking tests, independent of the held-out files."""
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from markings import unchanged


def fixture(label, kind="R", family="RES", library="passives"):
    ref = kind + "7"
    sch = ET.fromstring("<eagle><schematic><libraries/><parts/></schematic></eagle>")
    brd = ET.fromstring("<eagle><board><elements/></board></eagle>")
    lib = ET.SubElement(sch.find(".//libraries"), "library", name=library)
    ds = ET.SubElement(ET.SubElement(lib, "devicesets"), "deviceset", name=family,
                       prefix=kind, uservalue="yes")
    ET.SubElement(ET.SubElement(ds, "devices"), "device", name="", package="PKG")
    ET.SubElement(sch.find(".//parts"), "part", name=ref, value=label,
                  deviceset=family, library=library, device="")
    ET.SubElement(brd.find(".//elements"), "element", name=ref, value=label,
                  package="PKG", library=library)
    row = dict(label=label, dnp=False, conflicts=[], role="passive", package="PKG",
               device=family, q=None, voltage=None, tolerance=None, mpn="")
    return dict(sch=sch, brd=brd), ref, row


@pytest.mark.parametrize("args", [
    ("6.8kR",), ("22kR 1%",), ("22pF 25V COG/NP0", "C", "CERAMIC"),
    ("47pF 50V C0G", "C", "CERAMIC"),
    ("B812A226K016ABC030", "C", "B812", "B812-CAP")])
def test_mark(args):
    doc, ref, row = fixture(*args)
    assert unchanged(doc, ref, row)
    el = doc["brd"].find(".//element")
    el.set("value", row["label"] + "x")
    assert not unchanged(doc, ref, row)
    doc["sch"].find(".//part").set("value", el.get("value"))
    assert not unchanged(doc, ref, row)


@pytest.mark.parametrize("args", [
    ("0kR",), ("1kR 101%",), ("1kr",), ("DNP",), ("1kR/2kR",),
    ("UNKNOWNMODEL123456",), ("12kR", "C"), ("15nF 0V NP0", "C"),
    ("1nF 20V COG/NP1", "C"), ("B812A226K016ABC030", "C", "B812", "other"),
    ("B812A226K016ABC030", "C", "B813", "B812-CAP"),
    ("B812A226K000ABC030", "C", "B812", "B812-CAP")])
def test_identical_unknown_or_inconsistent(args):
    assert not unchanged(*fixture(*args))


@pytest.mark.parametrize("failure", [
    dict(q=22), dict(voltage=5), dict(tolerance=2), dict(mpn="OTHER123"),
    dict(conflicts=["unresolved"]), dict(dnp=True), dict(device="C"),
    dict(role="trimmer"), dict(package="another")])
def test_reject_conflicting_metadata(failure):
    doc, ref, row = fixture("22kR 1%")
    row.update(q=22000, tolerance=1)
    assert unchanged(doc, ref, row)
    row.update(failure)
    assert not unchanged(doc, ref, row)


def test_reject_attribute_override_or_duplicate():
    doc, ref, row = fixture("2.2kR")
    ET.SubElement(doc["sch"].find(".//part"), "attribute", name="RESISTANCE", value="22")
    assert not unchanged(doc, ref, row)
    doc, ref, row = fixture("2.2kR")
    doc["brd"].find(".//elements").append(doc["brd"].find(".//element"))
    assert not unchanged(doc, ref, row)
