"""Post-score paired sensitivity. No decisions, labels or inputs are changed."""
import argparse
from collections import Counter
import json
from pathlib import Path
from recount_single import check, outcomes


def wins(rows, first, last):
    """Group by project before omitting one project at a time. Omit undefined rates."""
    boards = sorted({r["board"] for r in rows})
    stats = {}
    for name, numerator, denominator in (
        ("accuracy", "accurate", "cases"), ("location", "located", "locations"),
        ("falseReject", "falseReject", "correct"), ("misrepair", "misrepair", "written"),
        ("endToEnd", "repaired", "faults")
    ):
        def difference(rest):
            old, new = (outcomes(rest, m) for m in (first, last))
            if not old[denominator] or not new[denominator]:
                return None
            return round(100*(new[numerator]/new[denominator]-old[numerator]/old[denominator]), 4)
        changes = [difference([r for r in rows if r["board"] != b]) for b in boards]
        observed = [v for v in changes if v is not None]
        stats[name] = dict(deltaPP=difference(rows), n=len(observed),
                           low=min(observed, default=None), high=max(observed, default=None))
    return stats


def summary(report):
    check(report)
    rows = [r for r in report["rows"] if r["group"] == "main"]
    def count(mask):
        group = [r for r in rows if mask(r)]
        return dict(n=len(group), boards=len({r["board"] for r in group}),
                    released=sum(r["C"]["written"] for r in group),
                    corrected=sum(r["C"]["ok"] for r in group),
                    goodPreview=sum(r["C"]["previewOK"] for r in group),
                    wrong=sum(r["C"]["written"] and not r["C"]["ok"] for r in group))
    def fixes(r):
        return {s["site"] for s in r["steps"] if s.get("cause") in ("single ordering proof","independent nominal")
                and s.get("accepted")}
    def hard(r):
        return [s for s in r["truth"] if s.startswith("common:") and
                r["proofs"].get(s[7:], {}).get("unique")]
    def unchanged_release(r):
        return r["A"]["written"] and not r["A"]["ok"]
    groups = dict(
        veto=lambda r: r["A"]["written"] and not r["B"]["written"],
        priorMistakes=unchanged_release,
        priorErrorsVetoed=lambda r: unchanged_release(r) and not r["B"]["written"],
        accurateVetoed=lambda r: r["A"]["ok"] and not r["B"]["written"],
        removedMistakes=lambda r: unchanged_release(r) and (not r["C"]["written"] or r["C"]["ok"]),
        priorRefusals=lambda r: r["A"]["correct"] and not r["A"]["written"],
        rescuedSame=lambda r: r["sameCandidate"] and r["C"]["ok"] and not r["A"]["written"],
        lostCorrect=lambda r: r["A"]["ok"] and not r["C"]["ok"],
        newlyReleased=lambda r: r["C"]["written"] and not r["A"]["written"],
        objectionsCleared=lambda r: r["arbitration"] and all(i["cleared"] for i in r["arbitration"]),
        exactAfter=hard, changedByProof=fixes,
        matchedSync=lambda r: any(s.startswith("common:") and s in r["truth"] for s in fixes(r)),
        addedOrReplaced=lambda r: r["C"]["preview"] and not r["sameCandidate"],
        singleAtFault=lambda r: any(s.startswith("common:") and
                                   r["proofs"].get(s[7:],{}).get("single") for s in r["truth"]),
        singleEdit=lambda r: any(s["cause"]=="single ordering proof" and s["accepted"] for s in r["steps"]),
        isolated=lambda r: any(s["site"].startswith("identity:") and s["cleared"] for s in r["arbitration"]),
        localNotFull=lambda r: r["local"] and not r["C"]["written"],
        changedLocation=lambda r: set(r["truth"]) & (set(r["C"]["sites"])-set(r["A"]["sites"])),
        addedWrongSite=lambda r: set(r["C"]["sites"])-set(r["A"]["sites"])-set(r["truth"]),
        scanHit=lambda r: any(a["block"] and a["site"] in r["truth"] for a in r["scan"]["alerts"]),
    )
    reasons = Counter(i["reason"] for r in rows for i in r["arbitration"] if i["cleared"])
    return dict(postScore=True, counts={name:count(mask) for name,mask in groups.items()},
                clearedReasons=dict(reasons), leaveOneProjectOut=wins(rows,"A","C"))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("ledger", type=Path)
    args = cli.parse_args()
    print(json.dumps(summary(json.loads(args.ledger.read_bytes())), indent=2, allow_nan=False))
