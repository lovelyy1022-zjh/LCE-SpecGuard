"""Public manifest checks only. No network, injection or paid model calls."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import json

import pytest


spec = spec_from_file_location("test_pair_sources", Path(__file__).with_name("fresh_pair.py"))
m = module_from_spec(spec)
spec.loader.exec_module(m)


def test_unique_historical_and_new_owners():
    source = json.loads(m.MANIFEST.read_bytes())
    inventory = source["history"]["inventory"]
    used = m.history(inventory)
    assert len(used["repositories"]) == 3057
    assert len(used["files"]) == 6700
    assert len(used["revisions"]) == 2502
    assert len(inventory) == 803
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

    monkeypatch.setattr(m.last, "classes", lambda _: {"R9": {"templateFree": True}})
    pad = '<pad name="1" drill="0.7"/>'
    pad2 = '<pad name="2" drill="0.7"/>'
    smd = '<smd name="2"/>'
    assert sample(pad + pad2)["freeThrough"]
    assert not sample(pad + smd)["through"]
    assert not sample(pad + pad2 + smd)["through"]
    assert not sample(pad + '<pad name="2" drill="0"/>')["through"]
    monkeypatch.setattr(m.last, "classes", lambda _: {"R9": {"templateFree": False}})
    assert not sample(pad + pad2)["freeThrough"]


def test_readme_license():
    msg = b"PCB project licensed under https://creativecommons.org/licenses/by-sa/3.0/"
    assert m.license_id("example/board", msg, msg) == "CC-BY-SA-3.0"
    with pytest.raises(ValueError):
        m.license_id("example/board", b"Hardware non-commercial only", msg)
    with pytest.raises(ValueError):
        m.license_id("example/board", b"Public project", b"CC BY NC SA 3.0")


def test_through_priority():
    base = dict(templateFree=1, freeThrough=0, through=0, strictPeer=2, noClass=2,
                noPeer=2, repo="example/new")
    assert m.order(dict(base, freeThrough=1, through=1)) < m.order(base)
    assert m.order(base) < m.order(dict(base, templateFree=0, through=9))



def test_full_cohort_counts():
    source = json.loads(m.MANIFEST.read_bytes())
    candidates = source["selection"]["candidates"]
    assert len(candidates) == 860
    assert sum(x.get("reason") == "metadata only" for x in candidates) == 256
    assert sum(x.get("reason") == "archive unavailable" for x in candidates) == 222
    assert sum("reason" not in x for x in candidates) == 18
    stats = [x["structure"] for x in m.projects()]
    assert sum(x["eligible"] for x in stats) == 159
    assert sum(bool(x["through"]) for x in stats) == 3
    assert sum(bool(x["templateFree"]) for x in stats) == 2
    assert sum(x["through"] for x in stats) == 46
    assert sum(x["freeThrough"] for x in stats) == 0
