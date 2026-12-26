"""Independent, offline recount of the public roles09 report.

All rates are numerator / denominator counts. A zero denominator is undefined.
Only main rows enter the action and transfer analyses. A verified action or
a staged candidate is never counted as a released repair. This tool cannot
revalidate XML or infer the outcome of edits that were never published.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re


FLAGS = ("noPeer", "strictPeer", "noClass")
TRIPLES = ("lost-value-open", "lost-common-open")
PLAN = {
    "main": Counter(("clean notation order value open common common lost lost lost lost "
                     "common-open common-value open-open lost-open lost-value "
                     "lost-value-open lost-value-open lost-common-open lost-common-open").split()),
    "residual": Counter(("clean", "lost", "open", "common")),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def strings(items):
    return isinstance(items, list) and all(isinstance(x, str) and x for x in items)


def validate(row):
    truth = row["truth"]
    require(all(isinstance(row[k], str) and row[k] for k in ("id", "board", "kind")), "identity")
    require(row["group"] in PLAN and all(strings(row[k]) for k in
            ("truth", "old", "new", "probe", "recheck", "rawProbe")), "invalid site lists")
    labels = [] if row["kind"] in ("clean", "notation", "order") else row["kind"].split("-")
    require(Counter(s.partition(":")[0] for s in truth) == Counter(labels), "fault composition")
    refs = set()
    for site in truth:
        typ, _, target = site.partition(":")
        ref, _, pad = target.partition(".")
        require(ref not in refs and re.fullmatch(r"[RC]\d+[a-zA-Z]?", ref) and
                (bool(pad) if typ == "open" else ref == target), "invalid true location")
        refs.add(ref)
    for diag, combined in (("old", "probe"), ("new", "recheck")):
        require(set(row[combined]) == set(row[diag]) | set(row["rawProbe"]), "review union")
    for flag in (*FLAGS, "missing", "unique", "fixed", "isolated", "noPackage", "attested", "blocked"):
        require(type(row[flag]) is bool, "invalid boolean")
    require(row["missing"] == ("lost" in labels) and
            (row["missing"] or not any(row[k] for k in ("unique", "fixed", "isolated", "noPackage"))),
            "missing-component flags")
    require(row["noPeer"] == (row["unique"] and row["isolated"] and not row["fixed"]) and
            row["strictPeer"] == (row["noPeer"] and row["noPackage"]) and
            (not row["noClass"] or row["noPeer"]), "peer stratum")
    for version in ("control", "candidate", "final"):
        v = row[version]
        require(all(type(v[k]) is bool for k in ("written", "ok", "strict")) and
                (v["written"] or not (v["ok"] or v["strict"])), "credit without write")

    checks, preview, pending = row["checks"], row["preview"], row["pending"]
    require(isinstance(checks, list) and strings(preview) and strings(pending), "action records")
    for c in checks:
        require(isinstance(c["site"], str) and c["site"] and isinstance(c["reason"], str) and
                type(c["ok"]) is bool and type(c["rolledBack"]) is bool, "invalid action")
        require(c["rolledBack"] == (not c["ok"]) == bool(c["reason"]), "rollback drift")
    require(len({c["site"] for c in checks}) == len(checks), "duplicate action")
    passed = {c["site"] for c in checks if c["ok"] and not c["rolledBack"]}
    require(len(set(preview)) == len(preview) and set(preview) <= passed, "unverified preview")
    require(not preview or not row["candidate"]["written"], "preview mixed with candidate")
    if row["final"]["written"]:
        require(row["candidate"] == row["final"] and not row["blocked"] and row["attested"]
                and not preview and not pending and checks
                and all(c["ok"] and not c["rolledBack"] for c in checks), "unsafe release")


def metrics(rows, diagnosis, version, stored):
    faults = [r for r in rows if r["truth"]]
    issued = [r for r in rows if r[version]["written"]]
    hits = sum(len(set(r["truth"]).intersection(r[diagnosis])) for r in rows)
    counts = dict(n=len(rows), faults=len(faults), normal=len(rows)-len(faults),
                  correct=sum(bool(r["truth"]) == bool(r[diagnosis]) for r in rows),
                  detected=sum(bool(r[diagnosis]) for r in faults),
                  fp=sum(bool(r[diagnosis]) and not r["truth"] for r in rows),
                  total=sum(len(r["truth"]) for r in faults), located=hits,
                  exact=sum(set(r["truth"]) == set(r[diagnosis]) for r in faults),
                  reported=sum(len(set(r[diagnosis])) for r in rows))
    writes = dict(writes=len(issued), bad=sum(not r[version]["ok"] for r in issued),
                  ok=sum(bool(r["truth"]) and r[version]["ok"] for r in issued),
                  strict=sum(bool(r["truth"]) and r[version]["strict"] for r in issued),
                  normalWrites=sum(not r["truth"] for r in issued))
    for key, result in ((diagnosis, counts), (version, writes)):
        for metric, value in result.items():
            observed = stored[key][metric]
            require(type(observed) is int and observed == value, "mismatch " + key + "." + metric)

    def rate(n, d):
        return {"numerator": n, "denominator": d}

    return dict(accuracy=rate(counts["correct"], len(rows)),
                falsePositive=rate(counts["fp"], counts["normal"]),
                detection=rate(counts["detected"], len(faults)),
                localization=rate(hits, counts["total"]),
                misrepair=rate(writes["bad"], len(issued)),
                restoration=rate(writes["ok"], len(faults)),
                normalWrites=writes["normalWrites"])


def transition(pairs, read):
    cells = Counter((read(a), read(b)) for a, b in pairs)
    return dict(both=cells[True, True], singleOnly=cells[True, False],
                tripleOnly=cells[False, True], neither=cells[False, False])


def transfer(pairs):
    """Same board + exact lost site. Recovery always concerns the entire case."""
    result = dict(n=len(pairs), boards=len({a["board"] for a, b in pairs}))
    for version, diag in (("control", "old"), ("final", "new")):
        def lost_hit(row):
            return any(s.startswith("lost:") and s in row[diag] for s in row["truth"])
        result[version] = dict(
            lostHit=transition(pairs, lost_hit),
            allHits=transition(pairs, lambda r: set(r["truth"]) <= set(r[diag])),
            exact=transition(pairs, lambda r: set(r["truth"]) == set(r[diag])),
            restored=transition(pairs, lambda r: r[version]["ok"]))
    return result


def match_pairs(main):
    def index(kinds):
        table = {}
        for r in main:
            if r["kind"] not in kinds:
                continue
            site, = [s for s in r["truth"] if s.startswith("lost:")]
            key = r["board"], site
            require(key not in table, "repeated pair key")
            table[key] = r
        return table
    single, triple = index(("lost",)), index(TRIPLES)
    require(len(single) == 48 and single.keys() == triple.keys(), "incomplete matched pairs")
    pairs = [(single[k], triple[k]) for k in sorted(single)]
    for a, b in pairs:
        require(all(a[k] == b[k] for k in (*FLAGS, "unique", "fixed", "isolated", "noPackage")),
                "paired labels disagree")
    return pairs


def actions(rows):
    attempts = [(r, c) for r in rows for c in r["checks"]]
    rolled = [(r, c) for r, c in attempts if c["rolledBack"]]
    withheld = [r for r in rows if r["candidate"]["written"] and not r["final"]["written"]]
    released = [r for r in rows if r["final"]["written"]]
    old_bad = [r for r in rows if r["control"]["written"] and not r["control"]["ok"]]
    old_ok = [r for r in rows if r["truth"] and r["control"]["ok"]]

    def any_rollback(row):
        return any(c["rolledBack"] for c in row["checks"])

    def outcomes(group):
        return dict(n=len(group), withheld=sum(not r["final"]["written"] for r in group),
                    equivalent=sum(r["final"]["ok"] for r in group),
                    mismatch=sum(r["final"]["written"] and not r["final"]["ok"] for r in group))

    def positions(key):
        data = [(r, s) for r in rows for s in r[key]]
        return dict(cases=sum(bool(r[key]) for r in rows), actions=len(data),
                    exactSite=sum(s in r["truth"] for r, s in data))

    def blocked(group):
        return dict(n=len(group), mismatches=sum(not r["candidate"]["ok"] for r in group),
                    validFaultRepairs=sum(bool(r["truth"]) and r["candidate"]["ok"] for r in group),
                    equivalentNormal=sum(not r["truth"] and r["candidate"]["ok"] for r in group))

    return dict(cases=len(rows), attemptedCases=sum(bool(r["checks"]) for r in rows),
                attempts=len(attempts), passed=sum(c["ok"] for _, c in attempts),
                rejected=sum(not c["ok"] for _, c in attempts),
                rejectedReasons=dict(Counter(c["reason"] for _, c in attempts if not c["ok"])),
                rolledBack=len(rolled), rollbackCases=sum(any_rollback(r) for r in rows),
                rolledBackOutsideTruth=sum(c["site"] not in r["truth"] for r, c in rolled),
                rollbackWithPreview=sum(any_rollback(r) and bool(r["preview"]) for r in rows),
                preview=positions("preview"), pending=positions("pending"),
                candidates=len(released)+len(withheld), released=len(released),
                candidateWithheld=blocked(withheld),
                reviewVeto=blocked([r for r in withheld if r["blocked"]]),
                oldMismatches=outcomes(old_bad), oldSuccessfulRepairs=outcomes(old_ok),
                oldMismatchesWithRollback=outcomes([r for r in old_bad if any_rollback(r)]),
                newMismatches=sum(not r["final"]["ok"] and not
                                  (r["control"]["written"] and not r["control"]["ok"]) for r in released))


def _review(report):
    rows = report["rows"]
    require(len(rows) == len({r["id"] for r in rows}) == 288, "case inventory")
    for r in rows:
        validate(r)
    boards = {r["board"] for r in rows}
    require(len(boards) == 12, "board count")
    for board in boards:
        for split, plan in PLAN.items():
            require(Counter(r["kind"] for r in rows if r["board"] == board and r["group"] == split)
                    == plan, "unbalanced project")
    main = [r for r in rows if r["group"] == "main"]
    residual = [r for r in rows if r["group"] == "residual"]
    groups = dict(main=main, residual=residual, missing=[r for r in main if r["missing"]],
                  triple=[r for r in main if r["kind"] in TRIPLES])
    groups.update({flag: [r for r in main if r[flag]] for flag in FLAGS})
    result = {}
    for name, sample in groups.items():
        published = report["summary"][name]
        result[name] = {}
        metrics(sample, "new", "candidate", published)
        for version, stage, review in (("control", "old", "probe"), ("final", "new", "recheck")):
            diagnosis = review if name == "residual" else stage
            result[name][version] = metrics(sample, diagnosis, version, published)
        # Only the post-review stage supplies the exact residual-location metric.
        if name == "residual":
            require(all(len(r["truth"]) <= 1 for r in sample), "residual scope")
    pairs = match_pairs(main)
    transfers = dict(all=transfer(pairs))
    for flag in FLAGS:
        transfers[flag] = transfer([(a, b) for a, b in pairs if a[flag]])
    return dict(metrics=result, pairs=transfers, actions=actions(main))


def review(report):
    """Return independent JSON-safe counts. Reject incompatible or inconsistent reports."""
    try:
        return _review(report)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("malformed public report") from exc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    try:
        result = review(json.loads(args.report.read_bytes()))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, sort_keys=True, indent=2))
