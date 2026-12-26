"""Entirely synthetic reports. No private samples, model responses or XML."""
import json
import runpy
import sys
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest

spec = spec_from_file_location("checked_secondary", Path(__file__).with_name("secondary.py"))
module = module_from_spec(spec)
spec.loader.exec_module(module)


def attempt(site, ok):
    return dict(site=site, ok=ok, reason="" if ok else "unsupported", rolledBack=not ok)


def cases():
    kinds = ("clean order notation value open common common lost lost lost lost "
             "common-value common-open open-open lost-open lost-value "
             "lost-value-open lost-common-open lost-value-open lost-common-open "
             "clean open common lost").split()
    rows = []
    for board in range(12):
        for i, kind in enumerate(kinds):
            location = i - 9 if 16 <= i <= 19 else i
            truth = [] if kind in ("clean", "order", "notation") else [
                f"{mode}:R{location*10+j+1}" + (".1" if mode == "open" else "")
                for j, mode in enumerate(kind.split("-"))]
            lost = kind.startswith("lost")
            no_peer = lost and location in (7, 8, 9)
            empty = dict(written=False, ok=False, strict=False)
            rows.append(dict(board=str(board), id=f"x{board}-{i}", kind=kind,
                             group="main" if i < 20 else "residual", truth=truth,
                             old=[], new=[], rawProbe=[], checks=[], preview=[], pending=[],
                             control=empty.copy(), candidate=empty.copy(), final=empty.copy(),
                             attested=False, blocked=False, missing=lost, unique=lost,
                             fixed=False, noPeer=no_peer, isolated=no_peer, noPackage=location == 7,
                             strictPeer=location == 7, noClass=location == 8))
    return rows


def publish(rows):
    for r in rows:
        r["probe"] = list(set(r["old"] + r["rawProbe"]))
        r["recheck"] = list(set(r["new"] + r["rawProbe"]))
    summary = {}
    main = [r for r in rows if r["group"] == "main"]
    groups = {"main": main, "residual": [r for r in rows if r["group"] == "residual"],
              "triple": [r for r in main if len(r["truth"]) == 3]}
    for k in ("missing", "noPeer", "strictPeer", "noClass"):
        groups[k] = [r for r in main if r[k]]
    for name, sample in groups.items():
        data = summary[name] = {}
        faults = sum(bool(r["truth"]) for r in sample)
        for key in ("control", "candidate", "final"):
            issues = [r for r in sample if r[key]["written"]]
            data[key] = dict(writes=len(issues), bad=sum(not r[key]["ok"] for r in issues),
                             ok=sum(r[key]["ok"] for r in issues if r["truth"]),
                             strict=sum(r[key]["strict"] for r in issues if r["truth"]),
                             normalWrites=sum(not r["truth"] for r in issues))
        for key in ("old", "new", "probe", "recheck"):
            fp = sum(bool(r[key]) for r in sample if not r["truth"])
            tp = sum(bool(r[key]) for r in sample if r["truth"])
            data[key] = dict(n=len(sample), faults=faults, normal=len(sample)-faults, fp=fp, detected=tp,
                             correct=len(sample)-faults-fp+tp, total=sum(len(r["truth"]) for r in sample),
                             located=sum(s in r[key] for r in sample for s in r["truth"]),
                             reported=sum(len(set(r[key])) for r in sample),
                             exact=sum(sorted(set(r[key])) == sorted(r["truth"]) for r in sample if r["truth"]))
    return dict(rows=rows, summary=summary)


def test_complete_report_cli_in_memory(monkeypatch, capsys):
    data = publish(cases())
    monkeypatch.setattr(sys, "argv", ["secondary.py", "synthetic.json"])
    monkeypatch.setattr(Path, "read_bytes", lambda path: json.dumps(data).encode())
    runpy.run_path(module.__file__, run_name="__main__")
    result = json.loads(capsys.readouterr().out)
    metric = result["metrics"]["main"]["final"]
    assert metric["accuracy"] == dict(numerator=36, denominator=240)
    assert metric["restoration"]["denominator"] == 204
    assert metric["localization"]["denominator"] == 360
    assert metric["misrepair"]["denominator"] == 0
    assert result["pairs"]["all"]["n"] == 48


def test_paired_transfer_and_residual():
    rows = cases()
    single, triple = rows[7], rows[16]
    single["old"] = list(single["truth"])
    single["control"] = dict(written=True, ok=True, strict=False)
    single["new"] = list(single["truth"])
    triple["new"] = list(triple["truth"]) + ["open:C9.2"]
    triple["checks"] = [attempt(s, True) for s in triple["truth"]]
    triple["attested"] = True
    triple["final"] = triple["candidate"] = dict(written=True, ok=True, strict=False)
    rows[21]["rawProbe"] = ["open:R211.2"]
    rows[21]["new"] = list(rows[21]["truth"])
    result = module.review(publish(rows[::-1]))
    pairs = result["pairs"]
    assert pairs["noPeer"]["n"] == 36 and pairs["noClass"]["n"] == 12
    assert pairs["strictPeer"]["control"]["restored"]["singleOnly"] == 1
    assert pairs["all"]["final"]["restored"]["tripleOnly"] == 1
    assert pairs["strictPeer"]["final"]["lostHit"]["both"] == 1
    assert pairs["strictPeer"]["final"]["exact"]["singleOnly"] == 1
    residual = result["metrics"]["residual"]
    assert residual["control"]["detection"]["numerator"] == 1
    assert residual["control"]["localization"]["numerator"] == 0
    assert residual["final"]["localization"]["numerator"] == 1


def test_preview_mismatch_veto_and_correct_candidate_withheld():
    rows = cases()
    early = rows[11]
    early["control"] = dict(written=True, ok=False, strict=False)
    one, two = early["truth"]
    early.update(checks=[attempt(one, True), attempt(two, False)], preview=[one], pending=[two])
    for i in (3, 4):
        rows[i].update(candidate=dict(written=True, ok=i == 4, strict=False),
                       checks=[attempt(rows[i]["truth"][0], True)], blocked=True)
    out = module.review(publish(rows))
    actions = out["actions"]
    assert actions["rollbackWithPreview"] == actions["oldMismatchesWithRollback"]["withheld"] == 1
    assert actions["preview"] == actions["pending"] == dict(cases=1, actions=1, exactSite=1)
    assert actions["reviewVeto"] == dict(n=2, mismatches=1, validFaultRepairs=1, equivalentNormal=0)
    assert actions["released"] == 0 and actions["attempts"] == 4
    assert out["metrics"]["main"]["final"]["restoration"]["numerator"] == 0


@pytest.mark.parametrize("damage", [
    lambda d: d["summary"]["main"]["final"].update(ok=1),
    lambda d: d["rows"][20].update(probe=["open:R1.2"]),
    lambda d: d["rows"][16].update(truth=["lost:C8", "value:C4", "open:R4.1"]),
    lambda d: d["rows"][16].update(noClass=True),
    lambda d: d["rows"][16].update(checks=[attempt("lost:C8", False)], preview=["lost:C8"]),
    lambda d: d["rows"][2].update(checks=[dict(attempt("common:R8", False), rolledBack=False)]),
    lambda d: d["rows"][16].update(final=dict(written=True, ok=False, strict=False)),
    lambda d: d["rows"][1].update(id=d["rows"][0]["id"]),
])
def test_reject_drift(damage):
    data = publish(cases())
    damage(data)
    with pytest.raises(ValueError):
        module.review(data)
