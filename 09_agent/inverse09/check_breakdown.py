"""Offline counts from anonymized rows. No original boards, API, simulator or receipts.

Run `python -B check_breakdown.py report.json` to emit JSON. In each repair block
ok and strict count faulty copies only. Legacy equivalents also include normal
writes. Divide ok by faults for recovery, bad by writes for misrepair. A matched
trial linked to a release is case-level evidence, not proof of a causal effect.
"""
import argparse
from collections import Counter
import json
from pathlib import Path


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _detection(rows, key):
    faults = [r for r in rows if r["truth"]]
    return dict(n=len(rows), faults=len(faults), normal=len(rows)-len(faults),
                correct=sum(bool(r["truth"]) == bool(r[key]) for r in rows),
                detected=sum(bool(r[key]) for r in faults),
                fp=sum(bool(r[key]) and not r["truth"] for r in rows),
                located=sum(len(set(r[key]) & set(r["truth"])) for r in rows),
                total=sum(len(r["truth"]) for r in rows),
                reported=sum(len(set(r[key])) for r in rows),
                exact=sum(set(r[key]) == set(r["truth"]) for r in faults))


def _repair(rows, key):
    writes = [r for r in rows if r[key]["written"]]
    faults = [r for r in writes if r["truth"]]
    normal = [r for r in writes if not r["truth"]]
    common = [r for r in rows if r["common"]]
    value = [r for r in common if r[key].get("restored", False)]
    return dict(faults=sum(bool(r["truth"]) for r in rows), writes=len(writes),
                faultWrites=len(faults), ok=sum(r[key]["ok"] for r in faults),
                strict=sum(r[key]["strict"] for r in faults),
                bad=sum(not r[key]["ok"] for r in writes),
                normalWrites=len(normal), normalOk=sum(r[key]["ok"] for r in normal),
                legacyOk=sum(r[key]["ok"] for r in writes),
                legacyStrict=sum(r[key]["strict"] for r in writes),
                # Each case in this design has at most one synchronized error.
                common=dict(cases=len(common), restored=len(value),
                            restoredOnly=sum(not r[key]["ok"] for r in value),
                            restoredAndComplete=sum(r[key]["ok"] for r in value),
                            complete=sum(r[key]["ok"] for r in common)))


def _scores(rows):
    return {**{k: _detection(rows, k) for k in ("old", "new", "probe", "recheck")},
            **{k: _repair(rows, k) for k in ("control", "candidate", "final")}}


def _spice(items):
    """Group counts refer to case/site trials, candidate counts to values."""
    complete = [(r, t) for r, t in items if t["complete"]]
    matched = [(r, t) for r, t in complete if t["matches"]]
    released = [(r, t) for r, t in matched if r["final"]["written"]
                and _site(t) in r["new"]]
    return dict(groups=len(items), cases=len({r["id"] for r, _ in items}),
                candidates=sum(t["count"] for _, t in items),
                simulated=sum(t["runs"] for _, t in items),
                cache=sum(t.get("cache", 0) for _, t in items),
                complete=len(complete), failed=len(items)-len(complete),
                issues=dict(Counter(t.get("issue") or "unspecified" for _, t in items
                                    if not t["complete"])),
                feasible=sum(t["feasible"] for _, t in items),
                zero=sum(t["feasible"] == 0 for _, t in complete),
                one=sum(t["feasible"] == 1 for _, t in complete),
                multiple=sum(t["feasible"] > 1 for _, t in complete),
                matches=len(matched), linkedRelease=len(released),
                linkedCopies=len({r["id"] for r, _ in released}),
                linkedTruth=sum(_site(t) in r["truth"] for r, t in released),
                linkedComplete=sum(_site(t) in r["truth"] and r["final"]["ok"]
                                   for r, t in released),
                suites=dict(Counter(t["role"] for _, t in items)))


def _site(t):
    return ("lost:" if t["missing"] else "common:") + t["ref"]


def _trials(rows):
    items = [(r, t) for r in rows for t in r["trials"]]
    return dict(all=_spice(items),
                functional=_spice([(r, t) for r, t in items if t["role"] != "diagnostic"]),
                diagnostic=_spice([(r, t) for r, t in items if t["role"] == "diagnostic"]))


def _sites(rows, prefix):
    pairs = [(r, site) for r in rows for site in r["truth"] if site.startswith(prefix)]
    exact = {k: sum(site in r[k] for r, site in pairs)
             for k in ("old", "new", "probe", "recheck")}
    trials = [(r, t) for r, site in pairs for t in r["trials"] if _site(t) == site]
    released = [r for r, site in pairs if site in r["new"] and r["final"]["written"]]
    return dict(total=len(pairs), exact=exact, released=len(released),
                complete=sum(r["final"]["ok"] for r in released),
                matchedTrials=_spice(trials))


def _compare(scores, all_spice, legacy):
    """Reproduce the original summary definitions, excluding billing."""
    def compare(actual, expected):
        for key, fields in actual.items():
            original = fields.copy()
            if key in ("control", "candidate", "final"):
                original = dict(writes=fields["writes"], bad=fields["bad"],
                                ok=fields["legacyOk"], strict=fields["legacyStrict"],
                                normalWrites=fields["normalWrites"])
            _require(original == expected[key], "score mismatch: " + key)

    for name, group in scores.items():
        if name in ("byKind", "byBoard"):
            _require(group.keys() == legacy[name].keys(), "partition mismatch")
            for k in group:
                compare(group[k], legacy[name][k])
        else:
            compare(group, legacy[name])
    restored = {k: scores["common"][k]["common"]["restored"] for k in ("control", "final")}
    _require(legacy["nominalRestored"] == restored, "restored mismatch")
    keys = ("groups", "candidates", "simulated", "feasible", "suites")
    _require({k: all_spice[k] for k in keys} == legacy["spice"], "SPICE mismatch")


def _validate(rows):
    _require(len(rows) == len({r["id"] for r in rows}), "duplicate case")
    for r in rows:
        _require(r["group"] in ("main", "residual"), "unknown split")
        sites = r["truth"]
        _require(len(sites) == len(set(sites)), "duplicate truth")
        for field, prefix in (("common", "common:"), ("missing", "lost:")):
            _require(sum(s.startswith(prefix) for s in sites) == int(r[field]), "site mismatch")
        for k in ("control", "candidate", "final"):
            stage = r[k]
            _require(all(type(stage[f]) is bool for f in ("written", "ok", "strict")), "stage type")
            if not stage["written"]:
                _require(not (stage["ok"] or stage["strict"] or stage.get("restored")), "unwritten")
            elif r["common"]:
                _require(type(stage["restored"]) is bool, "missing nominal check")
        if r["final"]["written"]:
            _require(r["candidate"] == r["final"], "candidate changed")
        trials = r["trials"]
        _require(len(trials) == len({_site(t) for t in trials}), "duplicate trial")
        for t in trials:
            _require(0 <= t["runs"] + t.get("cache", 0) <= t["count"]
                     and 0 <= t["feasible"] <= t["count"], "trial counts")
            _require((t["complete"] or not t["feasible"]) and
                     (not t["matches"] or t["feasible"] > 0), "invalid trial result")


def summarize(report):
    rows = report["rows"]
    _validate(rows)
    main = [r for r in rows if r["group"] == "main"]
    residual = [r for r in rows if r["group"] == "residual"]
    common = [r for r in main if r["common"]]
    lost = [r for r in main if r["missing"]]
    unique = [r for r in lost if r["unique"]]
    generic = [r for r in unique if not r["fixed"]]
    groups = dict(main=main, residual=residual, common=common, missing=lost, unique=unique,
                  genericUnique=generic, isolated=[r for r in generic if r["isolated"]],
                  multi=[r for r in main if len(r["truth"]) > 1])
    scores = {name: _scores(group) for name, group in groups.items()}
    for key in ("kind", "board"):
        scores["by" + key.title()] = {value: _scores([r for r in main if r[key] == value])
                                      for value in sorted({r[key] for r in main})}
    spice = {k: _trials(rs) for k, rs in {"all": rows, **groups}.items()}
    sites = {k: {p: _sites(rs, p + ":") for p in ("lost", "common")}
             for k, rs in groups.items()}
    if "summary" in report:
        _compare(scores, spice["all"]["all"], report["summary"])
    return dict(scores=scores, spice=spice, sites=sites, legacyChecked="summary" in report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    print(json.dumps(summarize(json.loads(parser.parse_args().report.read_bytes())),
                     indent=2, ensure_ascii=False, allow_nan=False))
