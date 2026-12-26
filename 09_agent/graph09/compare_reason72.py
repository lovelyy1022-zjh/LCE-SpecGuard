"""Offline replay of an ordered 72-question trial and independent circuit checks."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

import reason72 as trial
from reason72 import old, require
import check72_independent
import logic_prompt
sys.path.insert(0, str(old.HERE.parent / "witness09"))
sys.path.insert(0, str(old.HERE.parents[1] / "src"))
try:
    import branch_prompt
    from lce_specguard.branch_gate import reconcile
finally:
    del sys.path[:2]

ARMS = ("luna", "sol", "engine", "final")
PUBLIC = old.HERE / "sol72.json"


def solve(suite, job, proposal):
    """The solver gets a single problem string. No ID, paired case, labels or other answer."""
    messages = job["messages"]
    require(len(messages) == 1 and messages[0]["role"] == "user", "unexpected conversation")
    text = messages[0]["content"]
    evidence = (logic_prompt if suite == "graph" else branch_prompt).evaluate(text)
    choices = job["format"]["properties"]["answer"]["enum"]
    require(evidence["answer"] is None or evidence["answer"] in choices, "solver answer out of scope")
    result = reconcile(proposal, evidence)
    return dict(engine=result["computed"], final=result["answer"], decision=result["decision"],
                status=evidence["status"], checks=evidence["checks"])


def predict(rows):
    """Freeze all four responses before scoring; never use a label to arbitrate."""
    jobs = trial.questions()
    reference = trial.baseline()
    require(len(jobs) == len(rows) == 72, "require a complete run")
    suites = {k: {"rows": []} for k in old.SUITES}
    for idx, ((suite, job), receipt) in enumerate(zip(jobs, rows, strict=True), 1):
        trial.check_receipt(receipt, suite, job, idx)
        require(receipt["model"] == rows[0]["model"], "model changed")
        target = suites[suite]["rows"]
        luna = reference["suites"][suite]["choices"][old.LUNA][len(target)]
        sol = receipt["answer"]
        checked = solve(suite, job, sol)
        target.append(dict(case=job["case"], luna=luna, sol=sol, **checked,
                           payloadSHA256=receipt["payloadSHA256"], state=receipt["state"],
                           tier=receipt["tier"], reasoning=receipt["usage"]["reasoning"],
                           usage=receipt["usage"]))
    return dict(referenceSHA256=trial.PREVIOUS, requested=trial.MODEL, reported=rows[0]["model"],
                reasoningEffort=trial.EFFORT, maxCompletionTokens=trial.LIMIT, suites=suites)


def grade(suite, jobs, choices):
    values = old.decode(jobs, choices)
    counters = check72_independent.score(suite, choices)
    if suite == "graph":
        result = old.graph.score(values)
        directly = {k: result[k] for k in counters}
    else:
        result = old.breakdown(values)
        missing = result["byTask"]["missing"]
        multi = result["byTask"]["multi"]
        directly = dict(n=result["n"], correct=result["correct"], flips=result["flips"],
                        uniqueCorrect=missing["unique"]["recovered"],
                        deferredCorrect=missing["defer"]["retained"], multiCorrect=multi["correct"],
                        hits=multi["hits"], defects=multi["positives"], normal=multi["negatives"],
                        falseAlerts=multi["falseAlerts"])
    require(directly == counters, "independent counter disagreement")
    return result


def rates(a, b, fields):
    return {label: round(100*(b[name]-a[name])/den, 2) for label, name, den in fields}


def deltas(left, right):
    """Percentage points, including negative values for a decrease in false alarms."""
    graph_fields = [("accuracy", "correct", 48), ("recall", "hits", 24),
                    ("falsePositiveRate", "falseAlerts", 24), ("pairAccuracy", "flips", 24)]
    multi_fields = [("recall", "hits", 6), ("falsePositiveRate", "falseAlerts", 6)]
    return dict(graph=rates(left["graph"], right["graph"], graph_fields),
                missing24=rates(left["missing"], right["missing"], [("accuracy","correct",24)]),
                multi=rates(left["missing"]["byTask"]["multi"],
                            right["missing"]["byTask"]["multi"], multi_fields),
                accuracy72=round(100*(right["totalCorrect"]-left["totalCorrect"])/72, 2))


def summarize(suites):
    totals = {name: {} for name in ARMS}
    billing, decisions, corrections = {}, {}, {}
    all_usage = []
    for suite, (provider, n) in old.SUITES.items():
        jobs = provider.prepare(n)
        rows = suites[suite]["rows"]
        require([r["case"] for r in rows] == [j["case"] for j in jobs], "label alignment")
        for name in ARMS:
            values = [row[name] for row in rows]
            totals[name][suite] = grade(suite, jobs, values)
        decisions[suite] = dict(Counter(r["decision"] for r in rows))
        changes = Counter()
        # This section diagnoses changes only after prediction; truth never enters solve().
        refs = check72_independent._labels(suite)[1]
        for r in rows:
            expected = refs[r["case"]][0]
            changes["fixed"] += r["sol"] != expected and r["final"] == expected
            changes["broken"] += r["sol"] == expected and r["final"] != expected
        corrections[suite] = dict(changes)
        usage = [r["usage"] for r in rows]
        billing[suite] = trial.cost(usage)
        all_usage.extend(usage)
    billing["total"] = trial.cost(all_usage)
    billing["callsReportingReasoning"] = sum(x["reasoning"] > 0 for x in all_usage)
    billing["ratesPerMillionUSD"] = trial.RATES
    billing["source"] = "https://developers.openai.com/api/docs/pricing"
    for arm in totals.values():
        arm["totalCorrect"] = sum(arm[k]["correct"] for k in old.SUITES)
        arm["accuracy72"] = round(arm["totalCorrect"]/72, 6)
    delta = {a+"To"+b.title(): deltas(totals[a],totals[b])
             for a,b in (("luna","sol"), ("sol","final"), ("luna","final"))}
    return dict(arms=totals, deltaPoints=delta, usage=billing, decisions=decisions,
                changedCorrectness=corrections)


def rebuild(data):
    """Require an exact rerun of the checks and alignment before trusting public scores."""
    receipts = []
    for suite in old.SUITES:
        for r in data["suites"][suite]["rows"]:
            receipts.append(dict(index=len(receipts)+1, suite=suite, case=r["case"],
                                 model=data["reported"], tier=r["tier"], usage=r["usage"],
                                 effort=data["reasoningEffort"], answer=r["sol"], state=r["state"],
                                 payloadSHA256=r["payloadSHA256"]))
    restored = predict(receipts)
    restored["summary"] = summarize(restored["suites"])
    require(data == restored, "recorded evidence, usage or metrics changed")
    return restored["summary"]


def export(folder):
    jobs = trial.questions()
    rows = trial.read_run(folder, jobs)
    require(len(rows) == 72, "not all requests have receipts")
    for i, r in enumerate(rows, 1):
        require((folder/f"{i:02d}.started").read_text("ascii") == r["payloadSHA256"],
                "request reservation changed")
    data = predict(rows)
    data["summary"] = summarize(data["suites"])
    rebuild(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--receipts", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.receipts and args.out:
        data = export(args.receipts)
        with args.out.open("x", encoding="utf8", newline="\n") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
    elif args.out or args.receipts:
        parser.error("use both --receipts and --out to export, or neither to verify")
    else:
        data = old.read(PUBLIC)
    s = rebuild(data)
    for name, arm in s["arms"].items():
        g, m = arm["graph"], arm["missing"]
        x, y = m["byTask"]["missing"], m["byTask"]["multi"]
        print(name, "total", arm["totalCorrect"], "graph", g["correct"], g["hits"], g["falseAlerts"],
              g["unknown"], g["flips"], "missing", m["correct"], x["unique"]["recovered"],
              x["defer"]["retained"], "multi", y["hits"], y["falseAlerts"])
    print(s["usage"], s["decisions"], s["changedCorrectness"])
    print(s["deltaPoints"])


if __name__ == "__main__":
    main()
