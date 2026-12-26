"""Offline guards for the inverse09 source selection and verifier."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path

import pytest

spec = spec_from_file_location("tested_inverse", Path(__file__).with_name("fresh_inverse.py"))
fresh = module_from_spec(spec)
spec.loader.exec_module(fresh)


def test_selection():
    rows = fresh.projects()
    assert len({r["repo"].lower() for r in rows}) == 12
    assert len({f["sha256"] for r in rows for f in r["files"].values()}) == 24
    assert all(r["structure"]["eligible"] >= 4 for r in rows)


def test_inventory():
    source = json.loads(fresh.MANIFEST.read_bytes())
    pins = source["history"]["additionalPins"]
    used = fresh.history(pins)
    assert len(used["repositories"]) == 116
    assert all(set(pin["hashes"].values()) <= used["files"] for pin in pins)
    with pytest.raises(ValueError):
        fresh.history(pins[:-1])


def test_minimum(monkeypatch):
    monkeypatch.setattr(fresh.prev, "structural", lambda pair: {"eligible": 3})
    with pytest.raises(ValueError, match="eligible"):
        fresh.structural({})


def test_hardware_license():
    url = b"https://creativecommons.org/licenses/by-sa/3.0/"
    with pytest.raises(ValueError):
        fresh.license_id("sparkfun/test", b"Software " + url, b"Software " + url)
    assert fresh.license_id("sparkfun/test", b"Hardware " + url,
                            b"Hardware " + url) == "CC-BY-SA-3.0"
    with pytest.raises(ValueError):
        fresh.license_id("adafruit/test", b"Creative Commons Attribution/Share-Alike", b"")


def test_tamper(monkeypatch):
    pair = {"sch": b"schematic", "brd": b"board"}
    row = {"files": {k: {"sha256": fresh.digest(v)} for k, v in pair.items()},
           "structure": {"eligible": 5}}
    monkeypatch.setattr(fresh, "structural", lambda pair: {"eligible": 5})
    fresh.verify(row, pair)
    with pytest.raises(ValueError, match="changed EAGLE"):
        fresh.verify(row, {**pair, "brd": b"board "})
    with pytest.raises(ValueError, match="eligibility drift"):
        fresh.verify({**row, "structure": {"eligible": 6}}, pair)
