"""Public tests use synthetic rows; raw EAGLE copies remain private."""
from pathlib import Path

import pytest

import purchase as p
import order_trials_external as trial


def pair():
    return {k: f'<eagle><{root}><{node} name="R1" value="10k"/><{node} name="R10" value="20k"/></{root}></eagle>'.encode()
            for k, root, node in (("sch", "parts", "part"), ("brd", "elements", "element"))}


def test_binding():
    original = pair()
    revised = p.edit(original, {"R1": "1k"})
    assert p.shape(original) == p.shape(revised)
    assert p.shape(original) != p.shape(dict(original, sch=original["sch"].replace(b"R1", b"R2")))
    with pytest.raises(ValueError, match="wrong revision"):
        p.inspect(original, dict(revision="superseded"))
    with pytest.raises(ValueError, match="board mismatch"):
        p.inspect(original, dict(board="Lagopus_B", revision=p.asset("sources")["revision"]))


def test_no_evidence(tmp_path):
    assert p.inspect(pair()) == {}
    assert p.repair(pair(), None, tmp_path / "result") == []
    assert not list(tmp_path.iterdir())


def test_quantity():
    header = b"Designator,Manufacturer Part Number,Quantity\n"
    one = b"R1,ERJ-3EKF1002V,1\n"
    assert p.csv_parts(header + one) == {"R1": "ERJ-3EKF1002V"}
    for invalid in (one + one, one.replace(b",1\n", b",2\n")):
        with pytest.raises(ValueError):
            p.csv_parts(header + invalid)


@pytest.mark.parametrize("mpn,kind,case,q", [
    ("ERJ-3EKF2201V", "R", "0603", 2200),
    ("ERJ-2RKF4701X", "R", "0402", 4700),
    ("VJ0603Y103KXAAC", "C", "0603", 10000),
    ("VJ0603Y102KXAAC", "C", "0603", 1000),
    ("VJ0603Y473KXXAC", "C", "0603", 47000),
    ("VJ0603Y104KCXAC", "C", "0603", 100000),
])
def test_catalog(mpn, kind, case, q):
    assert p.manufacturer(mpn) == (kind, case, q)
    assert p.manufacturer(mpn + "0") is None


def test_duplicate_or_missing_placement():
    header = b"Part  Value Package Library Position (inch) Orientation\n"
    line = b"R1 10k 0603 LIB (1.5 1.3) R180\n"
    assert p.placements(header + line)["R1"][3] == p.Dec("38.1")
    with pytest.raises(ValueError):
        p.placements(header + line + line)
    with pytest.raises(ValueError):
        p.placements(line)


def test_reopen_rollback(monkeypatch, tmp_path):
    original = pair()
    unchanged = dict(original)
    target = tmp_path / "review"
    monkeypatch.setattr(p, "inspect", lambda *_: {"R1": {"state": "proposal", "value": 1000}})
    bundle = {"board": "demo", "revision": "v1"}
    monkeypatch.setattr(p, "assess", lambda *_: {"R1": {"state": "conflict"}})
    with pytest.raises(ValueError, match="unresolved"):
        p.repair(original, bundle, target)
    assert not list(tmp_path.iterdir()) and original == unchanged
    monkeypatch.setattr(p, "assess", lambda *_: {"R1": {"state": "match", "value": 1000}})
    assert p.repair(original, bundle, target) == ["R1"]
    verified = p.read_pair(target)
    assert p.edit(verified, {"R1": "10k"}) == original
    assert all(b'R10" value="20k"' in blob for blob in verified.values())
    with pytest.raises(ValueError, match="destination exists"):
        p.repair(original, bundle, target)
    assert original == unchanged and p.read_pair(target) == verified


def test_swap_keeps_row_count_and_invalidates_digest(monkeypatch):
    source = p.asset("sources")
    monkeypatch.setattr(p, "shape", lambda *_: source["boards"]["Lagopus_B"]["shape"])
    csv = b"Designator,Manufacturer Part Number,Quantity\nR2,ERJ-3EKF1002V,1\nR1,ERJ-3EKF1001V,1\n"
    assert len(p.csv_parts(csv)) == 2
    with pytest.raises(ValueError, match="digest"):
        p.bind(pair(), dict(board="Lagopus_B", revision=source["revision"], data={"csv": csv}))


def test_results():
    data = trial.read(Path(__file__).resolve().parent / "result.json")
    assert data["program"] == trial.program() and data["calls"] == 0
    for board, item in data["boards"].items():
        cases = item["cases"]
        assert len(cases) == 2 * item["sites"] + 1 == item["faulty"] + 1
        assert item["sites"] == len({r["ref"] for r in cases if r["ref"]})
        assert item["actions"] == sum(bool(r["actions"]) for r in cases)
        assert item["correct"] == sum(r["restored"] for r in cases)
        assert item["cleanWrites"] == sum(bool(r["actions"]) for r in cases if not r["ref"])
        expected = {"wrongBoard", "staleRevision", "swappedReferences"}
        if board == "Lemming_SMD":
            expected.add("olderAssembly")
        assert all(set(r["refusals"]) == expected for r in cases)
        assert item["controls"] == {k: len(cases) for k in expected}
        assert all({r["factor"] for r in cases if r["ref"] == ref} == {10, 0.1}
                   for ref in {r["ref"] for r in cases if r["ref"]})
