"""Offline verification of the independent supplementary EAGLE project list."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path

import pytest


spec = spec_from_file_location("extra_eagle_sources", Path(__file__).with_name("publish_extra_sources.py"))
m = module_from_spec(spec)
spec.loader.exec_module(m)


def test_supplementary_independence():
    data = json.loads(m.MANIFEST.read_bytes())
    prior = m.history(data["history"]["inventory"])
    assert (len(prior["repositories"]), len(prior["revisions"]), len(prior["files"])) == (4918, 3803, 9562)
    assert len(m.main.historical_owners(prior)) == 2431
    rows = m.projects()
    assert [x["id"] for x in rows] == [f"p{i:02}" for i in range(1, 1 + len(rows))]
    seen = m.layouts()
    assert len(seen) == 138
    for x in rows:
        assert x["repo"].lower().split("/")[0] not in m.main.historical_owners(prior)
        assert x["commit"] not in prior["revisions"]
        assert not {blob["sha256"] for blob in x["files"].values()} & prior["files"]
        assert 1 <= x["strictSlots"] <= min(4, x["structure"]["templateFree"])
        assert x["structure"]["templateFree"] <= min(x["structure"]["strictPeer"], x["structure"]["noClass"])
        assert all(old[k] != x["patterns"][k] for k in x["patterns"] for old in seen.values())
        seen[x["files"]["brd"]["sha256"]] = x["patterns"]


def test_all_attempted_archives_excluded_next_time():
    data = json.loads(m.MANIFEST.read_bytes())
    before = m.history(data["history"]["inventory"])
    after = m.exclusions()
    screen = data["selection"]
    assert 1 <= screen["checked"] == len(screen["candidates"]) <= 200
    attempted = {x["repo"].casefold() for x in screen["candidates"]}
    assert len(attempted) == screen["checked"]
    assert attempted == after["repositories"] - before["repositories"] == set(screen["inventory"])
    assert all(x["commit"] in after["revisions"] for x in screen["candidates"] if x["commit"])
    assert all(h in after["files"] for blobs in screen["inventory"].values() for h in blobs.values())
    screen["inventory"].popitem()
    with pytest.raises(ValueError, match="missing exclusion"):
        m.extend(before, screen["candidates"], screen["inventory"])


def test_manifest_corruption_and_changed_pairs(tmp_path):
    path = tmp_path / "changed.json"
    source = json.loads(m.MANIFEST.read_bytes())
    source["projects"][0]["strictSlots"] = 0
    path.write_text(json.dumps(source), encoding="utf8")
    with pytest.raises(ValueError, match="ledger"):
        m.checked(path, m.PIN)
    with pytest.raises(ValueError, match="changed EAGLE"):
        m.verify(m.projects()[0], {"brd": b"", "sch": b""})


def test_reject_unverified_upstream_and_preserve_existing_copy(monkeypatch, tmp_path):
    monkeypatch.setattr(m.main, "raw_file", lambda *_: b"changed upstream file")
    with pytest.raises(ValueError, match="changed upstream file"):
        m.fetch(tmp_path)
    assert not list(tmp_path.iterdir())
    row = m.projects()[0]
    target = tmp_path / row["id"]
    target.mkdir()
    for ext in ("brd", "sch"):
        (target / ("board." + ext)).write_bytes(b"original")
    with pytest.raises(ValueError, match="overwrite"):
        m.main.prev.store(tmp_path, row, {"brd": b"unexpected", "sch": b"unexpected"})
    assert all(p.read_bytes() == b"original" for p in target.iterdir())
