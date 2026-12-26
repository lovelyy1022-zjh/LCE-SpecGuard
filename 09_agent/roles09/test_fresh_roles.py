"""Check the complete exclusion inventory and sealed order without model or network access."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path

import pytest

spec = spec_from_file_location("tested_roles", Path(__file__).with_name("fresh_roles.py"))
fresh = module_from_spec(spec)
spec.loader.exec_module(fresh)


def test_frozen_inputs():
    rows = fresh.projects()
    assert len({r["repo"].casefold() for r in rows}) == 12
    assert len({f["sha256"] for r in rows for f in r["files"].values()}) == 24
    assert all(8 <= r["structure"]["connectedRefs"] <= 50 and
               r["structure"]["eligible"] >= 4 for r in rows)


def test_history_includes_unselected_archives():
    inventory = json.loads(fresh.MANIFEST.read_bytes())["history"]["inventory"]
    used = fresh.history(inventory)
    assert len(used["repositories"]) == 721
    assert len(used["files"]) == 492
    assert {repo.casefold() for repo in inventory["pool"]} <= used["repositories"]
    for hashes in inventory["archives"].values():
        assert set(hashes.values()) <= used["files"]
    for row in fresh.projects():
        fresh.prev.exclude(used, row)
    inventory["archives"].popitem()
    with pytest.raises(ValueError):
        fresh.history(inventory)


def test_family_and_file_reuse():
    inventory = json.loads(fresh.MANIFEST.read_bytes())["history"]["inventory"]
    used = fresh.history(inventory)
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
    pool = data["selection"]["candidates"]
    assert fresh.ranking(list(reversed(pool))) == pool
    rows = fresh.projects()
    assert len({r["repo"].split("/")[0] for r in rows}) == 2
    isolated = [r["structure"]["isolated"] for r in rows]
    assert all(isolated)
    assert sorted(min(2, x) for x in isolated) == [min(2, x) for x in reversed(isolated)]
    assert all(r["structure"]["isolatedPackageAlone"] <= r["structure"]["isolated"]
               <= r["structure"]["unique"] <= r["structure"]["eligible"] for r in rows)
