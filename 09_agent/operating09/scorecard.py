"""Pure count tables for the paired operating09 protocol.

No raw files, gold designs, model replies, usage records or candidate results
enter the calculation. The only repair outcomes are control and final releases.
In each diagnosis block, allSites allows extra alerts and exact forbids them.
All denominators are counts. Empty strata have no meaningful percentage.
"""
from collections import Counter
import re


_TRIPLES = ("lost-value-open", "lost-common-open")
_CLEAN = ("clean", "notation", "order")
_PLAN = {
    "main": Counter([*_CLEAN, "value", "open", "common", "common", *(["lost"] * 4),
                     "common-open", "common-value", "open-open", "lost-open", "lost-value",
                     *_TRIPLES, *_TRIPLES]),
    "residual": Counter(["clean", "lost", "common", "open"]),
}
_DIAG = ("old", "new", "probe", "recheck")
_RELEASE = ("control", "final")
_TYPES = ("lost", "value", "common", "open")


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _validate(rows):
    _require(len(rows) == 288, "expected the entire paired cohort")
    for row in rows:
        for field in ("board", "id", "kind"):
            _require(isinstance(row[field], str) and row[field].strip(), "invalid identifier")
        _require(row["group"] in _PLAN, "invalid split")
        for key in ("truth", *_DIAG):
            _require(isinstance(row[key], (list, tuple)) and
                     all(isinstance(s, str) and s.strip() for s in row[key]), "invalid sites")
        truth = row["truth"]
        kinds = [s.partition(":")[0] for s in truth]
        expected = [] if row["kind"] in _CLEAN else row["kind"].split("-")
        _require(Counter(kinds) == Counter(expected), "wrong fault composition")
        refs = set()
        for site in truth:
            kind, _, suffix = site.partition(":")
            ref, _, pad = suffix.partition(".")
            _require(re.fullmatch(r"[RC][0-9]+[A-Za-z]?", ref) and ref not in refs and
                     (bool(pad.strip()) if kind == "open" else suffix == ref), "invalid fault site")
            refs.add(ref)
        for flag in ("missing", "fixed", "unique", "isolated", "common"):
            _require(type(row[flag]) is bool, "invalid subgroup flag")
        _require(row["missing"] == ("lost" in kinds) and row["common"] == ("common" in kinds),
                 "fault label mismatch")
        _require(row["missing"] or not (row["fixed"] or row["unique"] or row["isolated"]),
                 "missing subgroup without loss")
        for key in _RELEASE:
            out = row[key]
            _require(all(type(out[k]) is bool for k in ("written", "ok", "strict")),
                     "invalid release verdict")
            _require(out["written"] or not (out["ok"] or out["strict"]), "credit without release")
            if "restored" in out:
                _require(type(out["restored"]) is bool and
                         (not out["restored"] or (row["common"] and out["written"])),
                         "invalid nominal restoration")
            if row["common"] and out["written"]:
                _require("restored" in out, "missing common-site verdict")
    _require(len({r["id"] for r in rows}) == len(rows), "duplicated case")
    boards = sorted({r["board"] for r in rows})
    _require(len(boards) == 12, "expected twelve boards")
    for board in boards:
        board_rows = [r for r in rows if r["board"] == board]
        for group, plan in _PLAN.items():
            _require(Counter(r["kind"] for r in board_rows if r["group"] == group) == plan,
                     "incorrect per-board case mix")
        targets = {s for r in board_rows if r["kind"] in _TRIPLES
                   for s in r["truth"] if s.startswith("lost:")}
        _require(len(targets) == 4, "reused triple missing location")
    return boards


def _diagnosis(rows, key):
    n, faults = len(rows), sum(bool(r["truth"]) for r in rows)
    report = dict(n=n, faults=faults, normal=n-faults, correct=0, detected=0, fp=0,
                  located=0, total=0, reported=0, exact=0, allSites=0, anySite=0)
    counts = {kind: dict(located=0, total=0) for kind in _TYPES}
    for r in rows:
        truth, alarms = set(r["truth"]), set(r[key])
        hit = truth & alarms
        report["correct"] += bool(truth) == bool(alarms)
        report["detected"] += bool(truth) and bool(alarms)
        report["fp"] += not truth and bool(alarms)
        report["reported"] += len(alarms)
        report["located"] += len(hit)
        report["total"] += len(truth)
        report["exact"] += bool(truth) and truth == alarms
        report["allSites"] += bool(truth) and truth <= alarms
        report["anySite"] += bool(hit)
        for site in truth:
            cell = counts[site.partition(":")[0]]
            cell["total"] += 1
            cell["located"] += site in hit
    # A wrong-side value alarm is not a match. Merge only after matching.
    counts["eitherValue"] = {k: counts["value"][k] + counts["common"][k] for k in ("located", "total")}
    report["byType"] = counts
    return report


def _release(rows, key):
    written = [r for r in rows if r[key]["written"]]
    faults = [r for r in written if r["truth"]]
    good = [r for r in faults if r[key]["ok"]]
    alarms = "old" if key == "control" else "new"
    # A normal write is never a successful repair. A normal write preserving
    # equivalence is still recorded but is not an electrical mismatch.
    return dict(writes=len(written), normalWrites=len(written)-len(faults), faultWrites=len(faults),
                ok=len(good), strict=sum(r[key]["strict"] for r in faults),
                bad=sum(not r[key]["ok"] for r in written),
                normalBad=sum(not r["truth"] and not r[key]["ok"] for r in written),
                common=sum(r["common"] for r in rows),
                restored=sum(r[key].get("restored", False) for r in faults),
                allSitesAndOk=sum(set(r["truth"]) <= set(r[alarms]) for r in good),
                exactAndOk=sum(set(r["truth"]) == set(r[alarms]) for r in good))


def _transition(pairs):
    c = Counter(pairs)
    return dict(n=sum(c.values()), neither=c[False, False], beforeOnly=c[True, False],
                afterOnly=c[False, True], both=c[True, True])


def _paired(rows):
    faulty = [r for r in rows if r["truth"]]
    return dict(
        correct=_transition((bool(r["truth"]) == bool(r["old"]), bool(r["truth"]) == bool(r["new"]))
                            for r in rows),
        detected=_transition((bool(r["old"]), bool(r["new"])) for r in faulty),
        located=_transition((s in r["old"], s in r["new"]) for r in faulty for s in r["truth"]),
        allSites=_transition((set(r["truth"]) <= set(r["old"]), set(r["truth"]) <= set(r["new"]))
                             for r in faulty),
        exact=_transition((set(r["truth"]) == set(r["old"]), set(r["truth"]) == set(r["new"]))
                          for r in faulty),
        writes=_transition((r["control"]["written"], r["final"]["written"]) for r in rows),
        ok=_transition((r["control"]["ok"], r["final"]["ok"]) for r in faulty),
        bad=_transition((r["control"]["written"] and not r["control"]["ok"],
                         r["final"]["written"] and not r["final"]["ok"]) for r in rows))


def _block(rows):
    result = {k: _diagnosis(rows, k) for k in _DIAG}
    result.update({k: _release(rows, k) for k in _RELEASE})
    result["paired"] = _paired(rows)
    for key in ("correct", "detected", "located", "allSites", "exact", "writes", "ok", "bad"):
        t = result["paired"][key]
        a, b = _DIAG[:2] if key in result["old"] else _RELEASE
        _require(result[a][key] == t["both"] + t["beforeOnly"] and
                 result[b][key] == t["both"] + t["afterOnly"], "paired totals disagree")
    return result


def _changes(rows):
    """Changed main cases only. Do not copy raw alerts or affected net names."""
    result = []
    for r in sorted(rows, key=lambda item: item["id"]):
        def outcome(key, verdict):
            alerts = set(r[key])
            out = r[verdict]
            return dict(reported=len(alerts), located=len(alerts.intersection(r["truth"])),
                        written=out["written"], ok=out["ok"], strict=out["strict"],
                        restored=out.get("restored", False))
        old, new = outcome("old", "control"), outcome("new", "final")
        if old != new or set(r["old"]) != set(r["new"]):
            changed = set(r["old"]) ^ set(r["new"])
            result.append(dict(id=r["id"], board=r["board"], kind=r["kind"], sites=len(r["truth"]),
                               changedAlerts=len(changed), before=old, after=new))
    return result


def summarize(rows):
    """Validate and aggregate all 288 anonymized rows. Raise ValueError on drift."""
    rows = list(rows)
    try:
        boards = _validate(rows)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("invalid or incomplete score row") from exc
    main = [r for r in rows if r["group"] == "main"]
    residual = [r for r in rows if r["group"] == "residual"]
    lost = [r for r in main if r["missing"]]
    generic = [r for r in lost if not r["fixed"]]
    generic_unique = [r for r in generic if r["unique"]]
    report = dict(
        main=_block(main), residual=_block(residual), missing=_block(lost),
        unique=_block([r for r in lost if r["unique"]]), generic=_block(generic),
        genericUnique=_block(generic_unique), isolated=_block([r for r in generic_unique if r["isolated"]]),
        common=_block([r for r in main if r["common"]]),
        single=_block([r for r in main if len(r["truth"]) == 1]),
        multi=_block([r for r in main if len(r["truth"]) > 1]),
        triple=_block([r for r in main if len(r["truth"]) == 3]),
        byKind={kind: _block([r for r in main if r["kind"] == kind]) for kind in sorted(_PLAN["main"])},
        residualByKind={k: _block([r for r in residual if r["kind"] == k]) for k in _PLAN["residual"]},
        byBoard={board: _block([r for r in main if r["board"] == board]) for board in boards},
        residualByBoard={board: _block([r for r in residual if r["board"] == board]) for board in boards},
        tripleByBoard={board: _block([r for r in main if r["board"] == board and r["kind"] in _TRIPLES])
                       for board in boards},
        mainChanges=_changes(main))
    for key, counts in (("main", (240, 204, 360)), ("residual", (48, 36, 36)), ("triple", (48, 48, 144))):
        data = report[key]["old"]
        _require((data["n"], data["faults"], data["total"]) == counts, "unexpected denominator")
    return report
