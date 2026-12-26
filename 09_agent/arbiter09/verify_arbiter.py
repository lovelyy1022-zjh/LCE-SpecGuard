"""Independent recount of the public per-case evidence. No predictions or network I/O."""
import argparse
from collections import Counter, defaultdict
from decimal import Decimal
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = spec_from_file_location("prior_recount", HERE.parent / "rescan09" / "independent.py")
base = module_from_spec(spec)
spec.loader.exec_module(base)
require, pct = base.require, base.pct
STAGES = {"control": ("previousCandidate", "control"), "raw": ("candidate", "rawAccepted"),
          "new": ("candidate", "final")}


def validate(rows):
    # Reuse the independent case/stratum checks, replacing the old, weaker library flag.
    base.validate([dict(r, fixed=r["hiddenValue"]) for r in rows])
    positions = {}
    for r in rows:
        key = r["id"]
        require(not r["fixed"] or r["hiddenValue"], key + " missed explicit marking")
        require(r["templateFree"] == (r["strictPeer"] and r["noClass"]), key + " strict template")
        require(not (r["hiddenValue"] and (r["noClass"] or r["noPeer"])), key + " marked template")
        require(r["missing"] or not any(r[x] for x in ("hiddenValue", "noClass", "noPeer", "noPackage")),
                key + " missing context")
        for fault in r["truth"]:
            if fault.startswith("lost:"):
                label = tuple(r[x] for x in ("templateFree", "strictPeer", "noClass", "noPeer",
                                             "noPackage", "hiddenValue", "unique", "isolated", "fixed"))
                require(positions.setdefault((r["board"], fault), label) == label, key + " class drift")
        before, control = r["previousCandidate"], r["control"]
        require(before["written"] == r["priorCandidate"], key + " prior candidate")
        require(not before["ok"] or before["written"], key + " prior phantom")
        if control["written"]:
            require(before["written"] and before["ok"] == control["ok"] and
                    before["strict"] == control["strict"], key + " control promotion")
        if r["shared"]:
            require(before["ok"] == r["candidate"]["ok"] and
                    before["strict"] == r["candidate"]["strict"], key + " shared score")
        require(type(r["rawAccepted"]) is bool and (not r["rawAccepted"] or r["candidate"]["written"]),
                key + " raw promotion")
        require(r["blocked"] == (r["initialStop"] and not r["final"]["written"]), key + " stop")
        if r["final"]["written"]:
            require(r["checks"] and all(c["ok"] for c in r["checks"]) and not r["pending"],
                    key + " outstanding checks")
            if not r["rawAccepted"]:
                require(r["dissent"] and all(x["cleared"] for x in r["dissent"]), key + " override")
        require(isinstance(r["cross"], (list, dict)) and isinstance(r["joint"], (list, dict)),
                key + " inference details")


def accounting(rows, rates):
    """Recompute every stage using decimal token pricing, including each board-wide mask."""
    require({k: Decimal(str(x)) for k, x in rates.items()} ==
            {k: Decimal(x) for k, x in base.RATES.items()}, "unexpected price")
    sums = defaultdict(Counter)
    totals = defaultdict(Decimal)
    masks = Counter()
    for r in rows:
        expected = {"first", "probe"}
        for stage, condition in (("masked", r["masked"]), ("options", r["options"]),
                                 ("audit", r["priorCandidate"]),
                                 ("post", r["candidate"]["written"] and not r["shared"])):
            if condition:
                expected.add(stage)
        seen, valid = set(), set()
        for i, batch in enumerate(r["batches"]):
            stage = batch["stage"]
            require(stage == f"board{i:02}" and i < 4, "unordered mask")
            refs = set(batch["targets"])
            accepted = set(batch["valid"])
            require(1 <= len(refs) == len(batch["targets"]) <= 14 and not seen.intersection(refs),
                    "mask collision")
            require(accepted <= refs and len(accepted) <= batch["returned"] <= len(refs), "mask answers")
            masks.update(targets=len(refs), returned=batch["returned"], valid=len(accepted))
            seen |= refs
            valid |= accepted
            expected.add(stage)
        require(set(r["wide"]) <= seen, "wide inventory")
        require(set(r["usage"]) == expected, r["id"] + " receipt coverage")
        amount = Decimal(0)
        for stage, u in r["usage"].items():
            require(set(u) == {"prompt", "completion", "reasoning", "cached", "write"}
                    and all(type(x) is int and x >= 0 for x in u.values()), "token counters")
            plain = u["prompt"] - u["cached"] - u["write"]
            require(0 < u["prompt"] <= 272000 and plain >= 0 and u["reasoning"] <= u["completion"],
                    "token accounting")
            # Rates in hundredths of USD per million tokens. Reasoning is part of completion.
            cost = Decimal(200 * plain + 10 * u["cached"] + 250 * u["write"] +
                           1000 * u["completion"]) / 100_000_000
            amount += cost
            names = [stage, r["group"], "total"]
            if stage.startswith("board"):
                names.append("wholeBoard")
            for name in names:
                sums[name].update(u)
                sums[name]["calls"] += 1
                totals[name] += cost
        require(amount == Decimal(r["bill"]), r["id"] + " bill")
    ledger = {k: dict(v, usd=f"{totals[k]:.8f}") for k, v in sorted(sums.items())}
    return ledger, dict(masks)


def vote(row, stage):
    return row[stage] if stage == "rawAccepted" else row[stage]["written"]


def rejection(rows, candidate, stage):
    offered = {r["id"] for r in rows if r[candidate]["written"]}
    good = {r["id"] for r in rows if r[candidate]["ok"] and r["truth"]}
    invalid = {r["id"] for r in rows if r[candidate]["written"] and not r[candidate]["ok"]}
    accepted = {r["id"] for r in rows if vote(r, stage)}
    require(accepted <= offered, "vote without candidate")
    return dict(candidates=len(offered), correct=len(good), invalid=len(invalid),
                wronglyRejected=len(good - accepted), wronglyReleased=len(invalid & accepted),
                released=len(accepted), restored=len(good & accepted),
                falseRejectPct=pct(len(good - accepted), len(good)),
                badReleasePct=pct(len(invalid & accepted), len(accepted)),
                falseRejectIds=sorted(good - accepted), badReleaseIds=sorted(invalid & accepted))


def arbitration(rows):
    out = {label: rejection(rows, *args) for label, args in STAGES.items()}
    pairs = {}
    for label, (candidate, stage) in (("rawToFinal", STAGES["raw"]), ("controlToFinal", STAGES["control"])):
        details = {}
        for metric in ("correct", "bad", "falseReject"):
            def chosen(r, field, mode):
                c = r[field]
                eligible = c["written"] and c["ok"] and bool(r["truth"])
                if metric == "falseReject":
                    return eligible and not vote(r, mode)
                return vote(r, mode) and (eligible if metric == "correct" else not c["ok"])
            a = {r["id"] for r in rows if chosen(r, candidate, stage)}
            b = {r["id"] for r in rows if chosen(r, *STAGES["new"])}
            details[metric] = dict(both=len(a & b), beforeOnly=sorted(a - b), afterOnly=sorted(b - a))
        pairs[label] = details
    out["pairs"] = pairs
    return out


def recount(data):
    rows = data["rows"]
    validate(rows)
    fees, masks = accounting(rows, data["rates"])
    total = base.subset(rows)
    summary = data["summary"]
    require(summary["costs"] == {k: v for k, v in fees.items() if k not in ("main", "residual", "wholeBoard")},
            "cost summary")
    if "audit" in data and "snapshots" in data["audit"]:
        require(sum(data["audit"]["snapshots"].values()) == fees["total"]["calls"], "snapshot count")
    for name, calculated in total.items():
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
    main = [r for r in rows if r["group"] == "main"]
    groups = dict(gate=main, triple=[r for r in main if len(r["truth"]) == 3])
    for flag in ("templateFree", "noPeer", "strictPeer", "missing", "common"):
        groups[flag] = [r for r in main if r[flag]]
    total["templateFree"] = base.section(groups["templateFree"])
    total["hiddenValue"] = base.section([r for r in main if r["hiddenValue"]])
    total["implicit"] = base.section([r for r in main if r["hiddenValue"] and not r["fixed"]])
    gates = {name: arbitration(part) for name, part in groups.items()}
    for label, stats in gates.items():
        for stage in STAGES:
            for key in ("candidates", "correct", "invalid", "wronglyRejected", "wronglyReleased"):
                require(stats[stage][key] == data["arbitration"][label][stage][key],
                        f"{label} {stage} {key} arbitration")
    inference = dict(
        rounds=dict(Counter(len(r["iterations"]) for r in main)),
        jointSolved=sum(bool(r["joint"].get("solved")) for r in main),
        examined=sum(len(r["wide"]) for r in main),
        cross=sum(len(r["cross"]) for r in main),
        dissentCases=sum(bool(r["dissent"]) for r in main),
        initialStop=sum(r["initialStop"] for r in main),
    )
    return dict(seal=data["seal"], all=total, arbitration=gates, fees=fees, wide=masks, inference=inference)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("report", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = recount(json.loads(args.report.read_bytes()))
    if args.out:
        with args.out.open("x", encoding="utf8") as f:
            json.dump(result, f, sort_keys=True, separators=(",", ":"))
            f.write("\n")
    stats = result["all"]
    for version in ("old", "new"):
        print(version, stats["main"][version]["pct"], "residual",
              stats["residual"][version]["pct"]["localization"], "triple",
              stats["triple"][version]["ok"], "template-free sites", stats["templateFree"]["sites"]["distinct"])
    print("false rejection %", {k: result["arbitration"]["gate"][k]["falseRejectPct"] for k in STAGES})
    print("board masks", result["wide"], "usage", result["fees"]["total"])


if __name__ == "__main__":
    main()
