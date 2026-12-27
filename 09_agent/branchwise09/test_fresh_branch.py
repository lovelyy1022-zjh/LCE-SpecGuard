"""Public manifest checks only. No network, injection or paid model calls."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import json

import pytest


spec = spec_from_file_location("test_branch_sources", Path(__file__).with_name("fresh_branch.py"))
m = module_from_spec(spec)
spec.loader.exec_module(m)


def test_unique_historical_and_new_owners():
    source = json.loads(m.MANIFEST.read_bytes())
    inventory = source["history"]["inventory"]
    used = m.history(inventory)
    assert len(used["repositories"]) == 3917
    assert len(used["files"]) == 7985
    assert len(used["revisions"]) == 2883
    assert len(inventory) == 860
    assert len(source["selection"]["candidates"]) == source["selection"]["checked"]
    assert all(h in used["files"] for files in inventory.values() for h in files.values())
    rows = m.projects()
    assert len({r["repo"].split("/")[0].casefold() for r in rows}) == len(rows) == 12
    assert len({f["sha256"] for r in rows for f in r["files"].values()}) == 24
    for r in rows:
        marks = m.aliases(r["repo"]) | m.aliases(r["stem"])
        assert not marks.intersection(used["aliases"])
        used["aliases"].update(marks)
        m.prev.exclude(used, r)
    inventory.popitem()
    with pytest.raises(ValueError, match="coverage"):
        m.history(inventory)


def test_priority():
    source = json.loads(m.MANIFEST.read_bytes())
    pool = source["selection"]["candidates"]
    used = m.history(source["history"]["inventory"])
    selected = m.select(used, reversed(pool))
    assert [x["repo"] for x in selected] == [x["repo"] for x in m.projects()]
    for row in m.projects():
        s = row["structure"]
        assert 4 <= s["passives"] <= 40 and 5 <= s["rcRefs"] <= 40
        assert 0 <= s["templateFree"] <= min(s["noClass"], s["strictPeer"])
        assert 0 <= s["freeThrough"] <= min(s["through"], s["templateFree"])
        assert s["strictPeer"] <= s["noPeer"] <= s["legacyNoPeer"] <= s["eligible"]


def test_must_not_use_unknown_sources():
    with pytest.raises(ValueError, match="license"):
        m.license_id("example/board", b"public board", b"please ask us")
    with pytest.raises(ValueError, match="restrictions"):
        m.license_id("example/board", b"hardware is proprietary", b"Creative Commons CC0 1.0 Universal")
    with pytest.raises(ValueError, match="unsafe path"):
        m.raw_file("example/board", "7"*40, "../board.sch")
    with pytest.raises(ValueError, match="origin"):
        m.raw_file("example/board", "main", "board.sch")


def test_changed_inputs():
    with pytest.raises(ValueError, match="changed EAGLE"):
        m.verify(m.projects()[0], {"sch": b"invalid", "brd": b"invalid"})


def test_inherited_nominal_filters():
    assert m.clue("R", "10K-1%") and m.clue("C", ".1UF-CER")
    assert not m.clue("R", "R0603") and not m.clue("C", "0402")



def test_through_hole_requires_real_pad_geometry(monkeypatch):
    from xml.etree.ElementTree import fromstring

    def sample(terms):
        root = fromstring(
            '<board><libraries><library name="d"><packages><package name="0603">' +
            terms + '</package></packages></library></libraries>' +
            '<elements><element name="R9" library="d" package="0603"/></elements></board>')
        return m.classes({"brd": root})["R9"]

    monkeypatch.setattr(m.last.last, "classes", lambda _: {"R9": {"templateFree": True}})
    pad = '<pad name="1" drill="0.7"/>'
    pad2 = '<pad name="2" drill="0.7"/>'
    smd = '<smd name="2"/>'
    assert sample(pad + pad2)["freeThrough"]
    assert not sample(pad + smd)["through"]
    assert not sample(pad + pad2 + smd)["through"]
    assert not sample(pad + '<pad name="2" drill="0"/>')["through"]
    monkeypatch.setattr(m.last.last, "classes", lambda _: {"R9": {"templateFree": False}})
    assert not sample(pad + pad2)["freeThrough"]


def test_readme_license():
    msg = b"PCB project licensed under https://creativecommons.org/licenses/by-sa/3.0/"
    assert m.license_id("example/board", msg, msg) == "CC-BY-SA-3.0"
    with pytest.raises(ValueError):
        m.license_id("example/board", b"Hardware non-commercial only", msg)
    with pytest.raises(ValueError):
        m.license_id("example/board", b"Public project", b"CC BY NC SA 3.0")


def test_cohort_ownership_and_metadata():
    src = json.loads(m.MANIFEST.read_bytes())
    used = m.history(src["history"]["inventory"])
    owners = m.historical_owners(used)
    rows = m.projects()
    assert len(owners) == 1624
    assert all(item["repo"].split("/")[0].casefold() not in owners for item in rows)
    assert all(item["structure"]["evidenceGroups"] == (
        int(bool(item["structure"]["mpnRefs"])) + int(bool(item["structure"]["through"]))) for item in rows)
    assert all(item["structure"]["passiveMPN"] <= min(
        item["structure"]["mpnRefs"], item["structure"]["eligible"]) for item in rows)


def test_mpn_must_belong_to_selected_device():
    from xml.etree.ElementTree import fromstring

    sch = fromstring("""
    <schematic><libraries><library name="d"><devicesets>
    <deviceset name="R"><devices><device name="chip">
    <technologies>
      <technology name="green"><attribute name="MPN" value="ERJ-3EKF1002"/></technology>
      <technology name="blue"><attribute name="MPN" value="ERJ-3EKF1003"/></technology>
    </technologies></device></devices></deviceset></devicesets></library></libraries>
    <parts>
        <part name="R1" library="d" deviceset="R" device="chip" technology="green"/>
        <part name="R2" library="d" deviceset="R" device="chip" technology="unused"/>
        <part name="C3"><attribute name="Mouser Part Number" value="123-GENERIC"/></part>
        <part name="U1"><attribute name="Manufacturer Part Number" value="MCP1234A"/></part>
        <part name="U2"><attribute name="MPN" value="MCP1234A"/></part>
        <part name="U3"><attribute name="MPN" value="X123456"/></part>
        <part name="U4"><attribute name="MPN" value="C123456"/></part>
    </parts></schematic>""")
    brd = fromstring("""
    <board><elements>
        <element name="R1"/><element name="R2"/><element name="C3"/>
        <element name="U1"/><element name="U2"><attribute name="MPN" value="MCP1234B"/></element>
        <element name="U4"/>
    </elements></board>""")
    assert m.manufacturer_info({"sch": sch, "brd": brd}) == {"R1": "ERJ-3EKF1002", "U1": "MCP1234A"}


def test_selection_order():
    base = dict.fromkeys(m.RANK, 0)
    base["repo"] = "test/example"
    part = dict(base, evidenceGroups=1, passiveMPN=4, mpnRefs=10)
    assert m.order(dict(base, templateFree=1)) < m.order(part)
    assert m.order(dict(part, through=1, evidenceGroups=2)) < m.order(part)



def test_fixed_sample_coverage():
    pool = json.loads(m.MANIFEST.read_bytes())["selection"]["candidates"]
    assert len(pool) == 654
    assert sum("reason" not in r for r in pool) == 55
    stats = [r["structure"] for r in m.projects()]
    assert sum(r["eligible"] for r in stats) == 117
    assert sum(bool(r["through"]) for r in stats) == 3
    assert sum(bool(r["templateFree"]) for r in stats) == 3
    assert sum(bool(r["mpnRefs"]) for r in stats) == 9
    assert sum(r["passiveMPN"] for r in stats) == 53

