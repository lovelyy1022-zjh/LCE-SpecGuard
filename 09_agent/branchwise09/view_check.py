"""Read paired EAGLE copies and optionally save an independently supported nominal preview."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from branch_inputs import check
from solve_design import pair
from cycle import unresolved
from joint_scan import gate
from view_audit import validate
import cf_audit
import device_panel as panel


def examine(before, state, edits, prior):
    rows = panel.evidence(state, prior)
    result = panel.inspect_edits(before, state, edits, rows) if edits else []
    left, hold, _ = unresolved(state)
    return dict(individual=result, proofs=rows, nominalConflicts=sorted(panel.conflicts(rows)),
                unmodified=panel.scan(before, state, prior["wide"]),
                remaining=sorted(left), unresolved=bool(hold),
                counterfactual=cf_audit.inspect(before, state))


def inspect(source, candidate=None, edits=(), preview=None):
    if bool(candidate) != bool(edits) or len(set(edits)) != len(edits):
        raise ValueError("declare each changed site exactly once with --candidate")
    if preview is not None:
        check(not preview.exists() and not preview.is_symlink() and preview.parent.is_dir(),
              "preview must be a new directory")
    before = pair(source)
    state = pair(candidate) if candidate else before
    if candidate:
        check(validate(before, state, list(edits)), "incorrect declared edits")
    prior = dict(wide={}, trials=[dict(ref=s.split(":", 1)[1], missing=True)
                                  for s in edits if s.startswith("lost:")])
    report = examine(before, state, edits, prior)
    report.update(approval="manual", previewWritten=False)
    if preview is None:
        return report
    with TemporaryDirectory(dir=preview.parent) as folder:
        new, ops, _, steps, stops = panel.repair(
            before, state, edits, prior, Path(folder), report["proofs"])
        report.update(steps=steps, stops=stops)
        if new == state or stops:
            return report
        checked = examine(before, new, ops, prior)
        report.update(after=checked, previewEdits=ops)
        if (not all(x["ok"] for x in checked["individual"]) or checked["remaining"]
                or checked["unresolved"] or checked["nominalConflicts"]
                or panel.blockers(checked["unmodified"]) or checked["counterfactual"]["veto"]):
            stops.append("independent review required")
            return report
        check(pair(source) == before and (not candidate or pair(candidate) == state),
              "source changed during inspection")
        check(gate.snapshot(preview, new) == new, "preview readback failed")
        report["previewWritten"] = True
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("--candidate", type=Path)
    cli.add_argument("--edit", action="append", default=[])
    cli.add_argument("--preview", type=Path)
    args = cli.parse_args()
    print(json.dumps(inspect(args.source, args.candidate, args.edit, args.preview),
                     ensure_ascii=False, indent=2, allow_nan=False))
