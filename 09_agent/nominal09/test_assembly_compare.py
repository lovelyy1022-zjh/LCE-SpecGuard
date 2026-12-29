"""Synthetic fixtures only. Never open a cohort, a project CSV or main verdicts."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assembly_compare as comp

BILL = (b"Component Type,Value,Designator,Footprint,Part Details\n"
        b"SMT Resistor,2k,R1,0603,FAKE001\n"
        b"SMT Capacitor,20nF,C1,0603,FAKE002\n")


def drawings(r="1k", c="100pF", serial="0", other=None):
    s = (f'<eagle><drawing><schematic><parts><part name="R1" value="{r}"/>'
         f'<part name="C1" value="{c}"/></parts></schematic></drawing></eagle>')
    p = (f'<eagle><drawing><board serial="{serial}"><elements>'
         f'<element name="R1" value="{other or r}" x="0"/>'
         f'<element name="C1" value="{c}"/></elements>'
         '<signals><signal name="SIG"/></signals></board></drawing></eagle>')
    return comp.b._serialize(comp.b._parse(dict(sch=s.encode(), brd=p.encode())))


def evidence(monkeypatch, state="unknown", expected=None, supported=False):
    def inspect(pair):
        names = comp.pairs(pair)["sch"][1]
        return dict(rows={r: dict(state=state, q=comp.quantity(n.get("value"), r[0]),
                                  expected=expected, supported=supported)
                          for r, n in names.items()})
    monkeypatch.setattr(comp.nominal, "inspect", inspect)


def test_only_synchronized_mismatches(monkeypatch):
    evidence(monkeypatch)
    before = drawings()
    assert comp.solve_pair(before, None) == ({}, before)
    edits, after = comp.solve_pair(before, BILL)
    assert edits == {"R1": 2000, "C1": 20000}
    assert comp.solve_pair(after, BILL) == ({}, after)
    assert comp.decide(drawings(other="2k"), BILL) == {"C1": 20000}
    assert comp.decide(drawings(c="1nF 25V"), BILL) == {"R1": 2000}
    assert comp.decide(drawings(), BILL.replace(b"2k", b"DNP")) == {"C1": 20000}


@pytest.mark.parametrize("state", ["conflict", "unreadable"])
def test_holds(monkeypatch, state):
    evidence(monkeypatch, state, 2000, True)
    assert not comp.decide(drawings(), BILL)


def test_internal_conflict(monkeypatch):
    evidence(monkeypatch, "mismatch", 2000, True)
    assert comp.decide(drawings(), None) == {"R1": 2000, "C1": 2000}
    assert comp.decide(drawings(), BILL) == {"R1": 2000}


@pytest.mark.parametrize("source, replacement", [(b'x="0"', b'x="8"'), (b"SIG", b"GND"),
                                                (b"20000pF", b"40000pF")])
def test_independent_reversal(monkeypatch, source, replacement):
    evidence(monkeypatch)
    before = drawings()
    edits, after = comp.solve_pair(before, BILL)
    assert source in after["brd"]
    after["brd"] = after["brd"].replace(source, replacement)
    with pytest.raises(ValueError):
        comp.validate(before, after, edits)


def test_no_manifest_before_confirmation(tmp_path, monkeypatch):
    def stop(_):
        raise ValueError("main is not sealed")
    monkeypatch.setattr(comp.nominal_flow, "confirm", stop)
    with pytest.raises(ValueError, match="main is not sealed"):
        comp.verified_manifest(tmp_path)
    with pytest.raises(FileNotFoundError, match="sealed.json"):
        comp.grade(tmp_path/"main", tmp_path/"sources", tmp_path/"output")
    with pytest.raises(ValueError, match="separate"):
        comp.independent(tmp_path/"main", tmp_path/"sources", tmp_path/"main"/"copies")


def synthetic(tmp_path, monkeypatch):
    root = tmp_path/"main"
    src = tmp_path/"sources"
    root.mkdir()
    (root/"locked.json").write_bytes(b"{}")
    rows = []
    cases, originals = {}, {}
    for i in range(12):
        board = f"sample{i}"
        original = drawings(r="2k", c="20nF", serial=board)
        files = {k: dict(sha256=comp.sha(v)) for k, v in original.items()}
        row = dict(id=board, files=files, commit=f"{i:040x}")
        key = comp.origin(row)
        originals[key] = comp.b._write_pair(root/"truth"/"originals"/key, original)
        if i < 2:
            raw = BILL if i == 0 else BILL.replace(b"2k", b"4k")
            row["assembly"] = dict(sha256=comp.sha(raw))
            (src/board).mkdir(parents=True)
            (src/board/"assembly.csv").write_bytes(raw)
        rows.append(row)
        for j in range(24):
            sites = ["common:R1"] if j else []
            before = drawings(r="1k" if j else "2k", c="20nF", serial=f"{i}-{j}")
            blind = comp.sha(comp.b._pack([comp.sha(before[x]) for x in comp.b._EXT]))[:24]
            if i < 2:
                comp.b._write_pair(root/"inbox"/blind, before)
            cases[blind] = dict(board=board, origin=key, sites=sites,
                                group="main" if j < 20 else "residual")
    manifest = dict(cases=cases, originals=originals)
    raw = comp.b._pack(manifest)
    (root/"truth"/"manifest.json").write_bytes(raw)
    monkeypatch.setattr(comp.nominal_flow, "confirm", lambda _: None)
    monkeypatch.setattr(comp, "check_inputs", lambda _: dict(seal=comp.sha(raw), jobs=cases))
    monkeypatch.setattr(comp.fresh_nominal, "projects", lambda: rows)
    evidence(monkeypatch)
    return root, src, tmp_path/"supplement"


def test_synthetic_pipeline(tmp_path, monkeypatch):
    root, src, out = synthetic(tmp_path, monkeypatch)
    read = comp.b._seal_read

    def forbid_gold(path, hashes):
        assert "originals" not in path.parts
        return read(path, hashes)

    monkeypatch.setattr(comp.b, "_seal_read", forbid_gold)
    comp.solve(root, src, out)
    assert not (out/"summary.json").exists()
    tickets = comp.obj(out/"protocol.json")["routes"]
    assert len(tickets) == 48
    assert all(set(t) == {"board", "commit", "csv"} for t in tickets.values())
    monkeypatch.setattr(comp.b, "_seal_read", read)
    comp.grade(root, src, out)
    result = comp.obj(out/"summary.json")["groups"]
    m = result["main"]
    assert (m["common"], m["covered"], m["onboardHits"], m["assemblyHits"]) == (38, 38, 0, 19)
    assert (m["assemblyWrongWrites"], m["assemblyHealthyWrites"], m["gained"]) == (20, 1, 19)
    assert result["residual"]["assemblyHits"] == 4
    monkeypatch.setattr(comp.b, "_seal_read", forbid_gold)
    csv = src/"sample0"/"assembly.csv"
    csv.write_bytes(BILL+b" ")
    with pytest.raises(ValueError, match="changed production"):
        comp.grade(root, src, out)
    csv.write_bytes(BILL)
    copy = out/"copies"/next(iter(tickets))/"assembly"/"board.sch"
    copy.write_bytes(b"changed")
    with pytest.raises(ValueError, match="sealed pair"):
        comp.grade(root, src, out)
    (out/"receipts.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="unsealed"):
        comp.grade(root, src, out)
