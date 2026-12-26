"""Offline manifest, non-overlap, structural priority and tamper checks."""
from collections import Counter
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path

import pytest


spec = spec_from_file_location("tested_rescan_sources", Path(__file__).with_name("fresh_rescan.py"))
fresh = module_from_spec(spec)
spec.loader.exec_module(fresh)


def inventory():
    return json.loads(fresh.MANIFEST.read_bytes())["history"]["inventory"]


def test_frozen_pairs():
    rows = fresh.projects()
    assert len({r["repo"].casefold() for r in rows}) == len(rows) == 12
    assert len({f["sha256"] for r in rows for f in r["files"].values()}) == 24
    assert Counter(r["license"]["id"] for r in rows) == {"CC-BY-SA-4.0": 6, "CC-BY-SA-3.0": 6}
    assert all(8 <= r["structure"]["connectedRefs"] <= 50 and
               r["structure"]["eligible"] >= 4 for r in rows)


def test_fully_exclude_reviewed_archives():
    archives = inventory()
    used = fresh.history(archives)
    assert len(used["repositories"]) == 833 and len(used["files"]) == 732
    assert len(used["revisions"]) == 339
    reviewed, untouched = fresh.previous()
    assert len(reviewed) == len(archives) == 112
    assert len(untouched) == 365 and all(set(r) == {"repo"} for r in untouched)
    assert {repo["repo"].casefold() for repo in reviewed} <= used["repositories"]
    assert {h for files in archives.values() for h in files.values()} <= used["files"]
    for row in fresh.projects():
        fresh.prev.exclude(used, row)
    archives.popitem()
    with pytest.raises(ValueError, match="archive drift"):
        fresh.history(archives)


def test_file_and_series_reuse():
    used = fresh.history(inventory())
    row = fresh.projects()[0]
    row["files"]["sch"]["sha256"] = next(iter(used["files"]))
    with pytest.raises(ValueError, match="files"):
        fresh.prev.exclude(used, row)
    row = fresh.projects()[0]
    row["stem"] = next(iter(used["series"])) + "_NewVariant"
    with pytest.raises(ValueError, match="series"):
        fresh.prev.exclude(used, row)


def test_tampered_selection(monkeypatch):
    source = json.loads(fresh.MANIFEST.read_bytes())
    source["projects"].reverse()

    class Tampered:
        @staticmethod
        def read_bytes():
            return json.dumps(source).encode()

    monkeypatch.setattr(fresh, "MANIFEST", Tampered)
    with pytest.raises(ValueError, match="manifest drift"):
        fresh.projects()


def test_wrong_design_bytes():
    row = fresh.projects()[0]
    with pytest.raises(ValueError, match="changed EAGLE"):
        fresh.verify(row, {"sch": b"substitution", "brd": b"substitution"})


def test_priority_and_counts():
    data = json.loads(fresh.MANIFEST.read_bytes())
    candidates = data["selection"]["candidates"]
    assert sum("reason" not in c for c in candidates) == 47
    assert sum(c.get("strictPeer", 0) for c in candidates) == 2
    counts = [r["structure"] for r in fresh.projects()]
    assert sorted(counts, key=fresh.order) == counts
    assert sum(x["strictPeer"] for x in counts) == 2
    assert sum(x["noPeer"] for x in counts) == 29
    assert all(0 <= x["strictPeer"] <= x["noPeer"] <= x["eligible"] for x in counts)
    assert fresh.order(dict(strictPeer=1, noPeer=1, noClass=0)) < fresh.order(
        dict(strictPeer=0, noPeer=5, noClass=5))


def test_family_sensitivity_metadata():
    spec = spec_from_file_location("metadata_check", Path(__file__).with_name("family_check.py"))
    family = module_from_spec(spec)
    spec.loader.exec_module(family)
    audit = family.review()
    assert audit == json.loads((fresh.HERE / "family_check.json").read_bytes())
    assert audit["omit"] == ["p03", "p09", "p10"]
    assert audit["omitIncludingPlatform"] == ["p03", "p09", "p10", "p12"]
    assert audit["comparisons"] == 12 * 833 + 66
    assert all(not (p["sameCommit"] or any(p["sameFiles"].values()))
               for p in audit["pairs"] if "sameFiles" in p)
    assert family.devices(["abc12e5", "12v", "3v"]) == {"abc12e5"}
