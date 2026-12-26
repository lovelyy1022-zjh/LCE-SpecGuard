"""Recount sealed case rows without the prediction, injection or grading modules.

Only the published labels, releases and usage in the public rows are inputs.
This checks arithmetic and protocol consistency, not original engineering files.
"""
import argparse
from collections import Counter, defaultdict
from decimal import Decimal
import json
from pathlib import Path
import re

TYPES = ("lost", "value", "common", "open")
MAIN = Counter(clean=1, order=1, notation=1, lost=4, common=2, open=1, value=1)
MAIN.update({"common-open": 1, "common-value": 1, "lost-open": 1, "lost-value": 1,
             "open-open": 1, "lost-common-open": 2, "lost-value-open": 2})
RESIDUAL = Counter(clean=1, common=1, lost=1, open=1)
OMIT = {"nine": {"p03", "p09", "p10"}, "eight": {"p03", "p09", "p10", "p12"}}
RATES = {"input": "2", "output": "10", "cached": "0.10", "write30m": "2.50"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def pct(n, d):
    return round(100 * n / d, 4) if d else None


def validate(rows):
    ids = {r["id"] for r in rows}
    require(len(ids) == len(rows) and all(re.fullmatch("[0-9a-f]{24}", k) for k in ids), "case IDs")
    boards = {r["board"] for r in rows}
    require(boards == {f"p{i:02}" for i in range(1, 13)}, "board list")
    require(len(rows) == 288, "incomplete cohort")
    for board in boards:
        for group, fixed in (("main", MAIN), ("residual", RESIDUAL)):
            distribution = Counter(r["kind"] for r in rows if r["board"] == board and r["group"] == group)
            require(distribution == fixed, f"{board} {group} distribution")
    enriched = "inspections" in rows[0]
    for row in rows:
        key = row["id"]
        for k in ("truth", "old", "new", "rawProbe", "probe", "recheck"):
            seq = row[k]
            require(len(seq) == len(set(seq)), f"{key} duplicate {k}")
            require(all(x.partition(":")[0] in TYPES and x.partition(":")[2] for x in seq),
                    f"{key} {k} malformed fault")
        kinds = sorted(x.split(":")[0] for x in row["truth"])
        expected = [] if row["kind"] in ("clean", "notation", "order") else row["kind"].split("-")
        require(kinds == sorted(expected), f"{key} fault type")
        require(row["missing"] == ("lost" in kinds) and row["common"] == ("common" in kinds),
                f"{key} stratum")
        no_peer = row["missing"] and row["unique"] and row["isolated"] and not row["fixed"]
        require(no_peer == row["noPeer"] and row["strictPeer"] == (no_peer and row["noPackage"]),
                f"{key} peer class")
        for col, field in (("old", "probe"), ("new", "recheck")):
            require(set(row[field]) == set(row["rawProbe"]) | set(row[col]), f"{key} residual union")
        for stage in ("control", "candidate", "final"):
            flag = row[stage]
            require(all(type(flag[k]) is bool for k in ("written", "ok", "strict")), f"{key} flags")
            require(not flag["ok"] or flag["written"], f"{key} phantom repair")
            require(not flag["strict"] or flag["ok"], f"{key} strict result")
        if row["final"]["written"]:
            require(row["candidate"] == row["final"] and not row["blocked"] and row["attested"],
                    f"{key} release mismatch")
        require(("inspections" in row) == enriched, "mixed schemas")
        if enriched:
            inspection = row["inspections"]
            alarms = {"lost:" + x["ref"] for x in inspection["before"] if x["alarm"] and x["ref"]}
            require(alarms == set(row["scanSites"]), f"{key} scanner sites")
            if row["candidate"]["written"]:
                require(inspection["after"] is not None and not any(x["block"] for x in inspection["after"]),
                        f"{key} unresolved remnant")
    return enriched


def fees(rows, rates):
    require({k: Decimal(str(v)) for k, v in rates.items()} ==
            {k: Decimal(v) for k, v in RATES.items()}, "unexpected prices")
    ledger = defaultdict(Counter)
    dollars = defaultdict(Decimal)
    for r in rows:
        expected = {"first", "probe"}
        for flag, stage in (("options", "options"), ("masked", "masked"), ("priorCandidate", "audit")):
            if r[flag]:
                expected.add(stage)
        if r["candidate"]["written"] and not r["shared"]:
            expected.add("post")
        require(not r["shared"] or (r["priorCandidate"] and r["candidate"]["written"]), "shared review")
        require(set(r["usage"]) == expected, r["id"] + " receipt coverage")
        case = Decimal(0)
        for stage, u in r["usage"].items():
            require(set(u) == {"prompt", "cached", "write", "completion", "reasoning"} and
                    all(type(v) is int and v >= 0 for v in u.values()), "usage fields")
            plain = u["prompt"] - u["cached"] - u["write"]
            require(plain >= 0 and u["reasoning"] <= u["completion"], "usage overlap")
            cost = (plain * Decimal("2") + u["cached"] * Decimal("0.10") +
                    u["write"] * Decimal("2.50") + u["completion"] * Decimal("10")) / 1_000_000
            case += cost
            for name in (stage, "total", r["group"]):
                ledger[name].update(u)
                ledger[name]["calls"] += 1
                dollars[name] += cost
        require(case == Decimal(r["bill"]), r["id"] + " bill")
    return {k: dict(v, usd=f"{dollars[k]:.8f}") for k, v in sorted(ledger.items())}


def count(rows, source, stage):
    truths = {(r["id"], x) for r in rows for x in r["truth"]}
    reports = {(r["id"], x) for r in rows for x in r[source]}
    hits = truths & reports
    positive = {case for case, _ in truths}
    alarms = {case for case, _ in reports}
    missed = {case for case, _ in truths - reports}
    extra = {case for case, _ in reports - truths}
    written = {r["id"] for r in rows if r[stage]["written"]}
    ok = {r["id"] for r in rows if r[stage]["ok"]}
    result = dict(n=len(rows), normal=len(rows)-len(positive), faults=len(positive),
                  detected=len(positive & alarms), correct=len(rows)-len(positive ^ alarms),
                  fp=len(alarms - positive), located=len(hits), total=len(truths), reported=len(reports),
                  anySite=len({case for case, _ in hits}), allSites=len(positive - missed),
                  exact=len(positive - missed - extra), writes=len(written), ok=len(ok & positive),
                  bad=len(written - ok), strict=sum(r[stage]["strict"] and bool(r["truth"]) for r in rows),
                  normalWrites=len(written - positive))
    result["pct"] = {name: pct(result[n], result[d]) for name, n, d in [
        ("accuracy", "correct", "n"), ("falsePositive", "fp", "normal"),
        ("detection", "detected", "faults"), ("localization", "located", "total"),
        ("precision", "located", "reported"), ("misrepair", "bad", "writes"),
        ("endToEnd", "ok", "faults")]}
    result["byType"] = {}
    for kind in TYPES:
        n, d, p = [sum(site.startswith(kind + ":") for _, site in bag) for bag in (hits, truths, reports)]
        result["byType"][kind] = dict(located=n, total=d, reported=p, pct=pct(n, d))
    return result


def paired(rows, a, b):
    changes = {}
    for name in ("correct", "located", "allSites", "ok", "bad"):
        delta = Counter()
        ids = {"oldOnly": [], "newOnly": []}
        for r in rows:
            label = set(r["truth"])
            one, two = set(r[a]), set(r[b])
            if name == "located":
                left, right = label & one, label & two
                delta.update(both=len(left & right), neither=len(label - left - right))
                for k, diff in (("oldOnly", left - right), ("newOnly", right - left)):
                    ids[k].extend(f'{r["id"]}/{x}' for x in sorted(diff))
                continue
            if name == "correct":
                x, y = bool(label) == bool(one), bool(label) == bool(two)
            elif name == "allSites":
                x, y = label <= one, label <= two
            else:
                x, y = [r[s]["ok"] if name == "ok" else r[s]["written"] and not r[s]["ok"]
                        for s in ("control", "final")]
            if name in ("ok", "allSites") and not label:
                continue
            if x != y:
                ids["oldOnly" if x else "newOnly"].append(r["id"])
            else:
                delta["both" if x else "neither"] += 1
        changes[name] = dict(both=delta["both"], neither=delta["neither"],
                             oldOnly=len(ids["oldOnly"]), newOnly=len(ids["newOnly"]), ids=ids)
    return changes


def sites(rows, a, b):
    # Any/full success counts whole cases targeting this site, never inferred partial repairs.
    groups = defaultdict(list)
    for r in rows:
        for fault in r["truth"]:
            if fault.startswith("lost:"):
                groups[(r["board"], fault)].append(r)
    details = []
    for (board, fault), cases in sorted(groups.items()):
        item = dict(board=board, fault=fault, n=len(cases))
        for version, alarm, repair in (("old", a, "control"), ("new", b, "final")):
            item[version] = dict(located=sum(fault in r[alarm] for r in cases),
                                 restored=sum(r[repair]["ok"] for r in cases))
        details.append(item)
    stats = dict(distinct=len(details), boards=len({key[0] for key in groups}), details=details)
    for version in ("old", "new"):
        stats[version] = dict(everLocated=sum(x[version]["located"] > 0 for x in details),
                              everRestored=sum(x[version]["restored"] > 0 for x in details),
                              alwaysRestored=sum(x[version]["restored"] == x["n"] for x in details))
    return stats


def section(rows, residual=False):
    a, b = ("probe", "recheck") if residual else ("old", "new")
    out = dict(old=count(rows, a, "control"), new=count(rows, b, "final"),
               paired=paired(rows, a, b), sites=sites(rows, a, b))
    for tag, col, stage in (("old", a, "control"), ("new", b, "final")):
        out[tag]["falseAlarms"] = [r["id"] for r in rows if not r["truth"] and r[col]]
        out[tag]["misrepairs"] = [r["id"] for r in rows if r[stage]["written"] and not r[stage]["ok"]]
    if residual:
        out["rawProbe"] = count(rows, "rawProbe", "final")["byType"]
    return out


def subset(rows):
    main = [r for r in rows if r["group"] == "main"]
    residual = [r for r in rows if r["group"] == "residual"]
    out = dict(main=section(main), residual=section(residual, True),
               multi=section([r for r in main if len(r["truth"]) >= 2]),
               triple=section([r for r in main if len(r["truth"]) == 3]))
    for flag in ("common", "missing", "unique", "noPeer", "strictPeer", "noClass"):
        out[flag] = section([r for r in main if r[flag]])
    for field, key in (("board", "byBoard"), ("kind", "byKind")):
        out[key] = {value: section([r for r in main if r[field] == value])
                    for value in sorted({r[field] for r in main})}
    return out


def recompute(report):
    rows = report["rows"]
    rescan = validate(rows)
    cost = fees(rows, report["rates"])
    result = dict(seal=report["seal"], fees=cost, all=subset(rows))
    if rescan:
        for key, skipped in OMIT.items():
            result[key] = subset([r for r in rows if r["board"] not in skipped])
            result[key]["excluded"] = sorted(skipped)
    summary = report["summary"]
    require(summary["costs"] == {k: v for k, v in cost.items() if k not in ("main", "residual")},
            "cost summary")
    if "audit" in report:
        require(sum(report["audit"]["snapshots"].values()) == cost["total"]["calls"], "audit usage")
    for name, calculated in result["all"].items():
        if name in ("byBoard", "byKind"):
            require(set(summary[name]) == set(calculated), name + " labels")
            items = [(k, v, summary[name][k]) for k, v in calculated.items()]
        else:
            items = [(name, calculated, summary[name])]
        for key, stats, existing in items:
            for version, release in (("old", "control"), ("new", "final")):
                field = {"old": "probe", "new": "recheck"}[version] if name == "residual" else version
                for group, keys in (
                    (field, ("n", "normal", "faults", "correct", "fp", "detected", "located",
                             "total", "reported", "exact")),
                    (release, ("writes", "normalWrites", "ok", "bad", "strict")),
                ):
                    for metric in keys:
                        require(stats[version][metric] == existing[group].get(metric),
                                f"{name} {key} {version} {metric} summary")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("report", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = recompute(json.loads(args.report.read_bytes()))
    if args.out:
        with args.out.open("x", encoding="utf8") as f:
            json.dump(result, f, sort_keys=True, separators=(",", ":"))
            f.write("\n")
    for session in ("all", "nine", "eight"):
        if session not in result:
            continue
        for version in ("old", "new"):
            s = result[session]
            print(session, version, s["main"][version]["pct"], "residual",
                  s["residual"][version]["pct"]["localization"], "triple",
                  s["triple"][version]["ok"], "strict sites", s["strictPeer"]["sites"]["distinct"])
    print("usage", result["fees"]["total"])


if __name__ == "__main__":
    main()
