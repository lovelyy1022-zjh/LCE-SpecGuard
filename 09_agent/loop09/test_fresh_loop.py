"""Public manifest checks only. No network, injection or paid model calls."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import json

import pytest


spec = spec_from_file_location("test_loop_sources", Path(__file__).with_name("fresh_loop.py"))
m = module_from_spec(spec)
spec.loader.exec_module(m)


def test_unique_historical_and_new_owners():
    source = json.loads(m.MANIFEST.read_bytes())
    inventory = source["history"]["inventory"]
    used = m.history(inventory)
    assert len(used["repositories"]) == 2254
    assert len(used["files"]) == 4467
    assert len(used["revisions"]) == 1750
    assert len(inventory) == 773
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
        assert 1 == s["templateFree"] <= min(s["noClass"], s["strictPeer"])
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

