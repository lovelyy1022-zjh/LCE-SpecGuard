"""Offline checks for assembly evidence, refusal and exact reconstruction."""
import json
from pathlib import Path
import sys

import pytest

import supply_scan as scan
import supply_trials as trials


def fixture():
    return {
        "sch": b'<schematic><parts><part name="R1" value="10k"/><part name="R10" value="1k"/></parts></schematic>',
        "brd": b'<board><elements><element name="R1" value="10k"/><element name="R10" value="1k"/></elements></board>'
    }


def test_no_evidence_is_silent(tmp_path):
    out = tmp_path / "out"
    assert scan.inspect(fixture()) == {}
    assert scan.repair(fixture(), None, out) == []
    assert not out.exists()


def test_inverse_and_unselected():
    data = fixture()
    changed = scan.update(data, {"R1": "4700"})
    assert all(b'R10" value="1k"' in x for x in changed.values())
    assert scan.update(changed, {"R1": "10k"}) == data
    with pytest.raises(ValueError):
        scan.update(data, {"R2": "1"})
    assert not trials.equivalent("R1", data, changed)


def test_conflicts_with_quantity_and_duplicates():
    heading = b"sample\n\nQuantity,Reference Designator,Description,Mfg,Mfg Part No.\n"
    line = b"1,R4,RES SMD 10K OHM 1% 1/10W 0402,Panasonic Electronic Components,ERJ-2RKF1002X\n"
    assert scan.parse_bom(heading + line, "sample")["R4"]["ohms"] == 10000
    for body in [line + line, b"2" + line[1:]]:
        with pytest.raises(ValueError):
            scan.parse_bom(heading + body, "sample")
    with pytest.raises(ValueError):
        scan.parse_bom(heading + line, "stale")


@pytest.mark.parametrize("token,expected", [
    ("0.3", "0.3"), ("4k7", "4700"), ("9k1", "9100"),
    ("1M", "1000000"), ("0.1m", None), ("DNP", None),
])
def test_value(token, expected):
    assert scan.ohms(token) == (scan.Decimal(expected) if expected else None)


def test_shape_or_stale_rejected():
    for rev in ["expired", scan.read_asset("sources")["commit"]]:
        with pytest.raises(ValueError, match="unbound or stale"):
            scan.inspect(fixture(), dict(board="gateway", revision=rev))


def test_pinned_history_and_catalog():
    saved = sys.path[:]
    try:
        trials.verify_history()
    finally:
        sys.path[:] = saved
    catalog = scan.read_asset("panasonic")
    assert len(catalog) == 12
    assert catalog["ERJ2BQFR30X"]["ohms"] == 0.3
    boards = scan.read_asset("sources")["boards"]
    assert boards["gateway"]["files"]["xy"]["sha256"] == boards["sensor_interface"]["files"]["xy"]["sha256"]


def test_readback_rejection(monkeypatch, tmp_path):
    original = fixture()
    saved = dict(original)
    destination = tmp_path / "candidate"
    monkeypatch.setattr(scan, "inspect", lambda *_: {"R1": dict(state="proposal", value=4700)})
    monkeypatch.setattr(scan, "assess", lambda *_: {"R1": dict(state="conflict")})
    with pytest.raises(ValueError, match="readback"):
        scan.repair(original, {}, destination)
    assert original == saved
    assert not (destination / "verified.json").exists()
    assert all(b'R10" value="1k"' in (destination / ("board." + side)).read_bytes()
               for side in ("sch", "brd"))
    with pytest.raises(FileExistsError):
        scan.repair(original, {}, destination)


def test_mouser_link():
    source = b"References,Qty,Description,Mouser\nR1,1,1k Resistor R0402,667-ERA-2VEB1001X\n"
    link = (b"a\nb\n1k Resistor|1|R1|R0402|[667-ERA-2VEB1001X]"
            b"(https://www.mouser.com/ProductDetail/Panasonic/ERA-2VEB1001X?x)\n")
    assert scan.mouser(source, link)["R1"]["mpn"] == "ERA2VEB1001X"
    with pytest.raises(ValueError, match="inconsistent"):
        scan.mouser(source, link.replace(b"1001X", b"4701X"))


def test_report():
    data = json.loads((Path(__file__).resolve().parent / "result.json").read_bytes())
    assert data["program"] == trials.program()
    assert data["cases"] == sum(len(x["cases"]) for x in data["boards"].values())
    assert data["cases"] == data["staleBlocked"] == data["changedBOMBlocked"]
    assert data["apiCalls"] == 0
    for board in data["boards"].values():
        cases = board["cases"]
        assert board["errors"] == sum(bool(c["ref"]) for c in cases)
        assert board["original"] == 1 and board["normalWrites"] == 0
        assert board["restored"] == sum(c["restored"] for c in cases)
        assert board["oldHit"] == sum(c["oldHit"] for c in cases)
        assert board["wrong"] == 0
        assert all(c["writes"] == ([c["ref"]] if c["restored"] else []) for c in cases)
        assert all({c["factor"] for c in cases if c["ref"] == r} == {10, 0.1}
                   for r in {c["ref"] for c in cases if c["ref"]})
