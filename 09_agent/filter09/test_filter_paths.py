"""Frozen records are only read. All wiring variations below live in memory."""
import json
import socket
from copy import deepcopy
from itertools import product
from pathlib import Path

import pytest

from check import main, render, replay, verified
from filter_paths import ROOT, check_claim, inspect_snapshot, validate
from lce_specguard09.facts09 import input_filter_path_facts


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny(*a, **kw):
        raise AssertionError("unexpected network access")
    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket, "create_connection", deny)


def component(ref, pins, footprint="", value=None):
    return dict(designator=ref, footprint=footprint, value=value,
                pins=[dict(pinNumber=str(i), pinName=name, net=net)
                      for i, (name, net) in enumerate(pins, 1)])


def board(*parts):
    members = {}
    for c in parts:
        for pin in c["pins"]:
            if pin["net"] is not None:
                members.setdefault(pin["net"], []).append(c["designator"] + "." + pin["pinNumber"])
    return dict(schemaVersion=1, components=list(parts),
                nets=[dict(net=k, pins=v) for k, v in members.items()])


def inspect(*parts):
    result = inspect_snapshot(json.dumps(board(*parts)).encode())
    assert result["executed"] is result["official"] is False
    return result["paths"]


def load(ref="U9", rtn="LOCAL", name="VSS"):
    return component(ref, [("VIN", "FEED"), (name, rtn), ("ENABLE", "GND")])


def cap(net="LOCAL", ref="C4"):
    return component(ref, [("1", net), ("2", "FEED")], "C0603", "47uF")


J = component("J7", [("P", "FEED"), ("N", "GND")])
FROZEN = ROOT / "frozen/case2_injected/input.json"


def test_real_snapshot_in_memory_delta():
    raw = FROZEN.read_bytes()
    snap = json.loads(raw)
    parts = snap["components"]
    u4 = next(c for c in parts if c["designator"] == "U4")
    next(p for p in u4["pins"] if p["pinName"] == "GND")["net"] = "ISO_RTN"
    view = validate(board(*parts))
    assert input_filter_path_facts(view, "VBUS")["state"] == "present"
    path, = inspect(*parts)
    assert path["state"] == "missing"
    a, b = path["loads"]
    assert (a["at"], a["matched"], a["returnNet"]) == ("U1.3", ["C1"], "GND")
    assert (b["at"], b["state"], b["otherReturns"]) == ("U4.14", "missing", ["C1"])
    assert [p["at"] for p in b["returnPins"]] == ["U4.7"]
    assert FROZEN.read_bytes() == raw


def test_two_return_domains():
    path, = inspect(J, load(), load("U3", "GND"), cap(), cap("GND", "C3"))
    assert path["state"] == "present"
    assert [x["matched"] for x in path["loads"]] == [["C3"], ["C4"]]


def test_no_global_fallback():
    path, = inspect(J, load(), cap("GND"))
    assert path["state"] == "missing"
    assert path["loads"][0]["returnNet"] == "LOCAL"


@pytest.mark.parametrize("name,net,reason", [
    ("IN", "GND", "no-return-pin"), ("GND_SENSE", "GND", "no-return-pin"),
    ("GND_2", None, "floating-return"),
    ("VSS", "FEED", "return-on-supply"), ("ADJ(GND)", "FB", "ambiguous-alternate"),
    ("GNDEN", "GND", "no-return-pin"), ("GND", None, "floating-return")])
def test_unproven_returns(name, net, reason):
    path, = inspect(J, load(name=name, rtn=net), cap("GND"))
    assert path["state"] == "unknown"
    assert path["loads"][0]["reason"] == reason
    assert check_claim(path, dict(at="U9.1", verdict="BYPASS_PRESENT", count="1+")) == "unresolved"


@pytest.mark.parametrize("other,state", [("LOCAL", "present"), ("GND", "unknown")])
def test_multiple_returns(other, state):
    u = component("U8", [("VIN", "FEED"), ("AGND", "LOCAL"), ("DGND", other)])
    path, = inspect(J, u, cap())
    assert path["state"] == state


@pytest.mark.parametrize("net,status", [(None, "floating"), ("FEED", "both-on-supply"),
                                         ("LED", "connected")])
def test_wrong_end(net, status):
    path, = inspect(J, load(), cap(net))
    assert path["state"] == "missing"
    assert path["capacitors"][0]["status"] == status


def test_ambiguous_package():
    c = component("C7", [("1", "LOCAL"), ("2", "FEED"), ("3", "GND")], "C0603")
    path, = inspect(J, load(), c)
    assert path["state"] == "unknown"


def test_entry_and_load_required():
    assert not inspect(load(), cap())
    assert not inspect(J, cap())
    r = component("R1", [("1", "LOCAL"), ("2", "FEED")], "R0603", "10k")
    assert inspect(J, load(), r)[0]["state"] == "missing"


def test_reversed_pin_order_and_bulk():
    c = cap()
    c["pins"].reverse()
    assert inspect(J, c, load()) == inspect(load(), cap(), J)
    assert inspect(J, c, load())[0]["state"] == "present"


def test_claim_bound_to_supply_pin():
    path, = inspect(J, load(), load("U2", "GND"), cap())
    ok = dict(at="U9.1", verdict="BYPASS_PRESENT", count="1+")
    assert check_claim(path, ok) == "consistent"
    assert check_claim(path, dict(ok, at="U2.1")) == "conflict"
    assert check_claim(path, dict(ok, at="U9.2")) == "wrong-endpoint"
    assert check_claim(path, dict(ok, count="0")) == "conflict"
    assert check_claim(path, dict(at="U2.1", count="0", verdict="missing_input_capacitor")) == "consistent"


def test_return_matrix():
    returns = ("GND", "LOCAL", "ISO")
    ends = returns + (None, "FEED", "SIGNAL")
    for left, right, a, b in product(returns, returns, ends, ends):
        path, = inspect(J, load("U1", left), load("U2", right), cap(a), cap(b, "C5"))
        for row, target in zip(path["loads"], (left, right), strict=True):
            expected = [r for r, net in (("C4", a), ("C5", b)) if net == target]
            assert row["matched"] == expected
            assert row["state"] == ("present" if expected else "missing")
        assert (path["state"] == "present") == ({left, right} <= {a, b})


@pytest.mark.parametrize("change", [
    lambda x: x["nets"].pop(),
    lambda x: x["nets"].append(x["nets"][0]),
    lambda x: x["nets"][0]["pins"].append("J7.1"),
    lambda x: x["nets"][0]["pins"].remove("J7.1"),
    lambda x: x["components"].append(J),
    lambda x: x["components"][0]["pins"].append(x["components"][0]["pins"][0]),
    lambda x: x.update(summary=dict(pinCount=0)),
    lambda x: x["nets"][0].update(pinCount=1),
    lambda x: x.update(schemaVersion=True),
])
def test_inconsistent_topology_rejected(change):
    data = deepcopy(board(J, load(), cap()))
    change(data)
    with pytest.raises(ValueError):
        inspect_snapshot(json.dumps(data).encode())


def test_readonly_cli(tmp_path):
    target = tmp_path / "check"
    args = ["--input", str(FROZEN), "--out", str(target)]
    assert main(args) == 0
    before = {p.name: p.read_bytes() for p in target.iterdir()}
    assert before["report.md"].decode() == render(json.loads(before["report.json"]))
    assert main(args) == 2
    assert before == {p.name: p.read_bytes() for p in target.iterdir()}
    bad = tmp_path / "bad.json"
    bad.write_bytes(b'{"schemaVersion":1,"schemaVersion":1}')
    assert main(["--input", str(bad), "--out", str(target / "bad")]) == 2
    assert not (target / "bad").exists()
    with pytest.raises(ValueError):
        verified(bad, "0"*64)


@pytest.mark.parametrize("parts,rc", [
    ((J, load(), cap()), 0),
    ((J, load(), load("U2", "GND"), cap()), 1),
    ((J, load(rtn=None), cap()), 1),
    ((J, cap()), 1),
])
def test_strict_cli(tmp_path, parts, rc):
    source, out = tmp_path / "input.json", tmp_path / "result"
    source.write_text(json.dumps(board(*parts)), encoding="utf8")
    assert main(["--strict", "--input", str(source), "--out", str(out)]) == rc
    assert (out / "report.md").is_file()


@pytest.mark.skipif(not (ROOT/"fix_R2/delivery/SHA256SUMS.txt").exists(), reason="historical replay archive required")
def test_locked_replay():
    results = replay()
    assert len(results) == 15 and len({r["inputSha256"] for r in results}) == 13
    missing = {"case3_555_breathing", "filt_555_nofilter_rename", "filt_555_wrongend"}
    for report in results:
        path, = report["paths"]
        case = Path(report["inputKey"]).parent.name
        assert path["state"] == ("missing" if case in missing else "present")
        assert all(x["check"] == "consistent" for x in path["answers"].values())
        assert len(path["loads"]) == (2 if case == "case2_injected" else 1)
