"""Graph evidence must be independent of displayed values and reject conflicting controls."""
from xml.etree import ElementTree as ET

import pytest

from part_evidence import identities, case_id, catalog
from part_trial import code, EXPECTED, HERE, manifest, read


def nodes(mpn="ERJ-3EKF1002V"):
    part = ET.Element("part", {"name": "R1", "value": "1000"})
    element = ET.Element("element", {"name": "R1", "value": "1000"})
    for node in (part, element):
        ET.SubElement(node, "attribute", {"name": "MPN", "value": mpn})
    return [part, element]


@pytest.mark.parametrize("mpn,kind,package,q", [
    ("ERJ-3EKF1002V", "R", "0603", 10000),
    ("ERJ3EKF22R0V", "R", "0603", 22),
    ("ERA-2VEB4701X", "R", "0402", 4700),
    ("CL10B104KB8NNNC", "C", "0603", 100000),
    ("C0603C180J5GACTU", "C", "0603", 18),
    ("CL21A106KOFNNNE", "C", "0805", 10000000),
])
def test_unmask_after_prediction(mpn, kind, package, q):
    parts = nodes(mpn)
    assert identities(parts, kind, package)["q"] == q
    for part in parts:
        part.set("value", "no candidate")
    assert identities(parts, kind, package)["q"] == q
    assert not identities(parts, kind, "1206")


@pytest.mark.parametrize("attr,value", [
    ("DNP", "1"), ("MPN", "stale"), ("MANUFACTURER", "not known"),
    ("MPN_2", "ERJ3EKF1001V"), ("MFR2", "other"), ("PACKAGE", "R0402")
])
def test_evidence_conflict(attr, value):
    pair = nodes()
    ET.SubElement(pair[0], "attribute", {"name": attr, "value": value})
    assert not identities(pair, "R", "0603")


def test_single_needs_other_evidence():
    pair = nodes()
    pair[1].clear()
    assert not identities(pair, "R", "0603")
    ET.SubElement(pair[0], "attribute", {"name": "MF", "value": "Panasonic"})
    assert identities(pair, "R", "0603")["q"] == 10000


def test_catalog():
    assert len(catalog()) == 22
    assert case_id("R", "EIA0603") == "0603"
    assert case_id("R", "EIA0603metric") is None
    assert not identities(nodes("UNKNOWN-1K-0603"), "R", "0603")


def test_controls_expose_shared_source_limit():
    data = read(HERE / "controls.json")
    assert data.pop("stale-both") == {"tests": 6, "proposals": 6}
    assert len(data) == 7
    assert all(v == {"tests": 16, "proposals": 0} for v in data.values())


def test_diagnostic_is_separate():
    rows = read(HERE / "post_trial.json")
    assert rows["alias"]["recoveredRefs"] == ["C3"]
    assert rows["aliasAndAdditionalModels"]["recoveredRefs"] == ["C3", "R1"]
    assert all(r["cases"] == 14 and r["restored"] == len(r["recoveredRefs"]) * 2
               and r["wrong"] == 0 for r in rows.values())
    assert read(HERE / "report.json")["totals"]["juchong"]["recovered"] == 0
    assert "ERJ3EKF3162V" not in catalog()


def test_frozen_rows():
    rows = manifest()
    assert {x["stage"] for x in rows} == {"development", "fresh"}
    report = read(HERE / "report.json")
    assert report["calls"] == 0
    assert report["trial"] == code(HERE / "part_trial.py")
    assert report["code"] == EXPECTED
    for project, cases in report["cases"].items():
        scores = report["totals"][project]
        assert scores["faults"] == sum(bool(c["ref"]) for c in cases)
        assert scores["prior"] == sum(c["priorExact"] for c in cases)
        assert scores["recovered"] == sum(c["restored"] for c in cases)
        assert scores["offered"] == sum(bool(c["writes"]) for c in cases)
        assert scores["normalWrites"] == sum(bool(c["writes"]) for c in cases if not c["ref"])
        assert len(cases) == len({(c["ref"], c["ratio"]) for c in cases})
        assert sum(not c["ref"] for c in cases) == 1
        assert all({c["ratio"] for c in cases if c["ref"] == r} == {10, 0.1}
                   for r in {c["ref"] for c in cases if c["ref"]})
