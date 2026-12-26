"""Read-only acceptance of a declared set of independent ideal branches.

One file describes design limits, the other the observed circuit. An LLM vote
is advisory. No edits are performed and no board-wide sign-off is implied.
"""
import argparse
import json
from pathlib import Path

from .branch_checks import verify


def reconcile(proposal, calculation):
    """Retain both sources; missing evidence always requires review."""
    supported = (calculation.get("status") == "resolved"
                 and bool(calculation.get("checks"))
                 and isinstance(calculation.get("answer"), str)
                 and bool(calculation["answer"]))
    derived = calculation["answer"] if supported else None
    if not supported:
        disposition = "manual"
    elif proposal in (None, "未知"):
        disposition = "computed"
    elif proposal != derived:
        disposition = "corrected"
    else:
        disposition = "confirmed"
    return dict(proposal=proposal, computed=derived, decision=disposition,
                answer=(proposal if disposition == "confirmed" else derived))


def review(expected, observations, proposal=None):
    """An unresolved branch blocks acceptance even if the other branches pass."""
    if proposal not in (None, "通过", "残留", "未知"):
        raise ValueError("expected a decision or no model vote")
    result = verify(expected, observations)
    resolved = result["status"] == "resolved"
    vote = ("通过" if result["pass"] else "残留") if resolved else None
    result.update(reconcile(proposal, dict(result, answer=vote)))
    result["failed"] = [row["branch"] for row in result["checks"] if row["pass"] is False]
    result["uncertain"] = [row["branch"] for row in result["checks"] if row["pass"] is None]
    return result


def _unique(items):
    result = dict(items)
    if len(items) != len(result):
        raise ValueError("duplicate key in circuit description")
    return result


def load(path):
    return json.loads(Path(path).read_bytes(), object_pairs_hook=_unique)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("contract", type=Path, help="required branches by unique ID")
    parser.add_argument("observed", type=Path, help="list of observed branches")
    parser.add_argument("--proposal", choices=("通过", "残留", "未知"))
    args = parser.parse_args(argv)
    try:
        result = review(load(args.contract), load(args.observed), args.proposal)
    except (OSError, ValueError, RecursionError):
        parser.error("unable to load a unique branch contract and observations")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if result["status"] != "resolved":
        return 2
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
