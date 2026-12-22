"""Derive sanitized fault groups and distinct simulated refs from confirmed outputs."""
from collections import Counter
from pathlib import Path
import json
import sys

from confirm import score, read, check, total, digest


def breakdown(root):
    # Recheck labels and predictions offline. Use confirm.py verify for the full input seal.
    check(digest((root / "labels.json").read_bytes()) == read(root / "seal.json")["labels"],
          "label drift")
    summary, detail = score(root)
    check(summary == read(root / "results.json"), "result drift")
    result = {}
    for arm, rows in detail.items():
        result[arm] = {kind: total([r for r in rows if r["kind"] == kind])
                       for kind in sorted({r["kind"] for r in rows})}
    coverage = {}
    for row in detail["daily"]:
        if row["kind"] != "clean":
            continue
        report = read(root / "predictions" / "daily" / row["key"] / "report.json")
        models = report["simulation"]["used"]
        coverage[str(row["board"])] = dict(used=len(models), all=report["connected"],
                                            models=dict(Counter(models.values())))
    result["coverage"] = coverage
    return result


if __name__ == "__main__":
    print(json.dumps(breakdown(Path(sys.argv[1]) / "confirm"), sort_keys=True, indent=2))
