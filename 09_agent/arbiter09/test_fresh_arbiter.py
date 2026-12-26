"""Offline provenance and sampling checks with no access to prediction files."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path

import pytest


spec = spec_from_file_location("test_arbiter_sources", Path(__file__).with_name("fresh_arbiter.py"))
m = module_from_spec(spec)
spec.loader.exec_module(m)


@pytest.mark.parametrize("kind, text", [
    ("C", ".1UF-CER"), ("C", "CAP_100nF-X7R"), ("R", "10K-1%"), ("R", "1K-1%"),
    ("R", "R_4k7"), ("C", "4µF"), ("R", "22OHM"), ("R", "0R"),
])
def test_hidden_nominal(kind, text):
    assert m.clue(kind, text)


@pytest.mark.parametrize("text", ["0402", "0603-CAP", "0805-NOOUTLINE", "RESISTOR", "CAP_CERAMIC"])
def test_not_nominal(text):
    assert all(not m.clue(kind, text) for kind in "RC")


def test_frozen_pairs():
    rows = m.projects()
    assert len({r["repo"].casefold() for r in rows}) == len(rows) == 12
    assert len({r["commit"] for r in rows}) == 12
    assert len({f["sha256"] for r in rows for f in r["files"].values()}) == 24
    assert {r["repo"].split("/")[0] for r in rows} == {"adafruit", "sparkfun"}
    for r in rows:
        a = r["structure"]
        assert 8 <= a["connectedRefs"] <= 50 and a["eligible"] >= 4
        assert a["templateFree"] <= min(a["strictPeer"], a["noClass"])
        assert a["strictPeer"] <= a["noPeer"] <= a["legacyNoPeer"] <= a["eligible"]


def test_historical_overlap():
    data = json.loads(m.MANIFEST.read_bytes())
    logs = data["history"]["inventory"]
    assert len(logs) == 365
    seen = m.history(logs)
    assert len(seen["repositories"]) == 1198
    assert {sha for item in logs.values() for sha in item.values()} <= seen["files"]
    previous = json.loads(m.past.MANIFEST.read_bytes())
    assert all(r["repo"].casefold() in seen["repositories"] for r in previous["selection"]["candidates"])
    for row in m.projects():
        marks = m.aliases(row["repo"]) | m.aliases(row["stem"])
        assert not marks.intersection(seen["aliases"])
        seen["aliases"].update(marks)
        m.prev.exclude(seen, row)
    logs.popitem()
    with pytest.raises(ValueError, match="historical coverage"):
        m.history(logs)


def test_short_devices_and_variants():
    assert m.aliases("chip_nRF24L01_RP-SMA") & m.aliases("Breakout-nRF24L01")
    assert m.aliases("Rail_Power_Converter_RevA") & m.aliases("Rail-Power-Converter-RevB")


def test_reject_altered_input():
    with pytest.raises(ValueError, match="changed EAGLE"):
        m.verify(m.projects()[0], {"sch": b"a", "brd": b"b"})

def test_priority_after_exclusions():
    data = json.loads(m.MANIFEST.read_bytes())
    pool = data["selection"]["candidates"]
    assert len(pool) == 283
    eligible = [r for r in pool if "reason" not in r]
    assert len(eligible) == 42
    selected = m.select(m.history(data["history"]["inventory"]), reversed(pool))
    assert [x["repo"] for x in selected] == [r["repo"] for r in m.projects()]
    assert sum(x["templateFree"] for x in selected) == 3
    assert sum(x["templateFree"] > 0 for x in selected) == 3
    assert m.aliases("modelABC-RFM22") & m.aliases("device_RFM22b")
    assert m.aliases("Dev_A-RFM_LoRa") & m.aliases("Board-B_RFM-LoRa")
