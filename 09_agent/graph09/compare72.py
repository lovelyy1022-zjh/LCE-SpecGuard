"""Offline, reproducible scoring for the 2026-12-26 model comparison.

No network, project input, or credentials. Private reports are needed only for
export. Replay of the published answer choices and metering is self-contained.
"""
import argparse
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import sys

import gpt_compare as graph
import gpt_probe
import local_compare as local
from scale import MODELS, OPTIONS

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "witness09"))
try:
    import missing_probe
    from missing_metrics import metrics as breakdown
finally:
    sys.path.pop(0)

LUNA = "gpt-6-luna"
NAMES = (LUNA, *local.PREFIX)
SUITES = {"graph": (graph, 24), "missing": (missing_probe, 12)}
RATE = {"input": "0.10", "output": "0.50", "unit": "USD per million tokens",
        "tier": "standard short, no cache", "asOf": "2026-12-26",
        "source": "https://developers.openai.com/api/docs/pricing"}
DATA = HERE / "luna72.json"


def require(ok, why):
    if not ok:
        raise ValueError(why)


def read(path):
    return json.loads(path.read_bytes(), object_pairs_hook=graph._unique)


def cost(rows):
    """List-price cost under this study's verified, noncached standard tier."""
    prompt = completion = 0
    for row in rows:
        require(len(row) == 2 and all(type(n) is int for n in row), "invalid metering")
        x, y = row
        require(0 < x <= 272000 and 0 <= y <= 128, "outside study token bounds")
        prompt += x
        completion += y
    total = (Decimal(RATE["input"])*prompt + Decimal(RATE["output"])*completion) / 1_000_000
    return dict(calls=len(rows), promptTokens=prompt, completionTokens=completion,
                usd=format(total, ".7f"))


def charges(graph_usage, missing_usage):
    require(len(graph_usage) == 48 and len(missing_usage) == 24, "incomplete charges")
    return dict(rates=RATE, firstTwo=cost(graph_usage[:2]), remaining46=cost(graph_usage[2:]),
                graph48=cost(graph_usage), missing24=cost(missing_usage),
                new70=cost(graph_usage[2:] + missing_usage), full72=cost(graph_usage + missing_usage))


def decode(jobs, values):
    require(len(jobs) == len(values), "wrong number of answers")
    result = {}
    for job, value in zip(jobs, values, strict=True):
        options = job["format"]["properties"]["answer"]["enum"]
        require(value is None or value in options, "unrecognized choice")
        result[job["case"]] = None if value is None else json.dumps({"answer": value})
    return result


def replay(data):
    """Recreate all metrics using only the public, ordered categorical answers."""
    require(data["qwenDigests"] == MODELS and data["qwenOptions"] == OPTIONS and
            data["qwenThink"] is False and data["lunaLimit"] == 128 and
            data["lunaReasoning"] == "none", "model controls changed")
    result = {}
    for suite, (probe, n) in SUITES.items():
        jobs = probe.prepare(n)
        batch = data["suites"][suite]
        require([j["case"] for j in jobs] == batch["order"], "case ordering changed")
        require(local.fingerprint(jobs) == batch["questionsSHA256"], "messages or schema changed")
        require(set(batch["choices"]) == set(NAMES), "model set changed")
        result[suite] = {}
        for model in NAMES:
            answers = decode(jobs, batch["choices"][model])
            if suite == "graph":
                score = graph.score(answers)
            else:
                score = breakdown(answers)
            values = batch["choices"][model]
            score["sameAnswerPairs"] = sum(a is not None and a == b
                                           for a, b in zip(values[::2], values[1::2], strict=True))
            if suite == "missing":
                labelled = missing_probe._cases()
                for task, categories in (("missing", ["A","B","C","保留"]), ("multi", ["通过","残留"])):
                    replies = [v for k, v in zip(batch["order"], values, strict=True) if labelled[k][1] == task]
                    score["byTask"][task]["selections"] = {v: replies.count(v) for v in categories}
            result[suite][model] = score
    result["cost"] = charges(data["suites"]["graph"]["lunaUsage"],
                             data["suites"]["missing"]["lunaUsage"])
    return result


def check_usage(rows, jobs, bodies, is_probe):
    require(len(rows) == len(jobs) == len(bodies), "incomplete usage log")
    for i, (item, job, body) in enumerate(zip(rows, jobs, bodies, strict=True), 1):
        require(item["order"] == i and item["httpStatus"] == 200 and item["finishReason"] == "stop",
                "missing success receipt")
        require(item["tier"] in ("default", "standard") and
                item["cached_tokens"] == item["cache_write_tokens"] == item["reasoning_tokens"] == 0,
                "usage requires a different pricing check")
        require(item["total_tokens"] == item["prompt_tokens"] + item["completion_tokens"],
                "inconsistent usage")
        if not is_probe:
            require(item["case"] == job["case"] and item["payloadSHA256"] == sha256(body).hexdigest(),
                    "payload changed")


def verify_gpt(folder, suite, report, jobs, first):
    """Check both the original prefix and the incremental logs. Never pay for replay."""
    reused = 2 if suite == "graph" else 0
    bodies = [gpt_probe.payload(job, LUNA, 128) for job in jobs]
    plan = read(folder / "plan.json")
    signature = sha256(b"\n".join(bodies)).hexdigest()
    base = "https://api.openai.com/v1"
    endpoint = sha256(json.dumps(gpt_probe.target(base)).encode()).hexdigest()
    for obj in (plan, report):
        require(obj["mode"] == "external" and obj["provider"] == "api.openai.com" and
                obj["model"] == LUNA and obj["suite"] == suite and
                obj["endpointSHA256"] == endpoint and obj["planSHA256"] == signature and
                obj["reusedRequests"] == reused and obj["plannedNewRequests"] == len(jobs)-reused,
                "invalid plan")
    require(report["usageKnown"] is True and report["reportedModel"] == LUNA and
            report["newAttempts"] == len(jobs)-reused, "incomplete model identity or usage")
    raw = (folder / "usage.jsonl").read_bytes().splitlines()
    rows = read(folder / "timing.json")
    require(rows == [json.loads(line, object_pairs_hook=graph._unique) for line in raw], "meter drift")
    check_usage(rows, jobs[reused:], bodies[reused:], False)
    if reused:
        prefix = read(first / "timing.json")
        check_usage(prefix, jobs[:2], bodies[:2], True)
        old = read(first / "report.json")
        require(old["complete"] is True and old["usageKnown"] is True and old["newAttempts"] == 2
                and old["model"] == old["reportedModel"] == LUNA
                and old["endpointSHA256"] == endpoint and old["planSHA256"] ==
                sha256(b"\n".join(bodies[:2])).hexdigest(), "probe identity mismatch")
        for j in jobs[:2]:
            key = j["case"]
            require(old["responses"][key] == read(first / (key+".json")) == report["responses"][key],
                    "probe changed")
        rows = prefix + rows
    usage = []
    for j, item in zip(jobs, rows, strict=True):
        key = j["case"]
        response = report["responses"][key]
        require(response == read(folder / (key+".json")), "response drift")
        pair = [response[k] for k in ("prompt_tokens", "completion_tokens")]
        require(pair == [item["prompt_tokens"], item["completion_tokens"]], "usage drift")
        usage.append(pair)
    for k in ("promptTokens", "completionTokens"):
        require(cost(usage)[k] == report[k], "token count mismatch")
        if reused:
            require(cost(usage[:2])[k] == old[k], "probe token mismatch")
    return usage


def verify_local(report, model, jobs):
    require(report["mode"] == "local" and report["digest"] == MODELS[model] and
            report["think"] is False and report["options"] == OPTIONS and
            report["questionsSHA256"] == local.fingerprint(jobs), "local model or corpus mismatch")
    for j in jobs:
        row = report["responses"][j["case"]]
        require(row["questionSHA256"] == local.fingerprint(j), "local question changed")
        require((row.get("issue") is None) == (row["answer"] is not None), "local status mismatch")


def export(store, first, full, missing):
    data = dict(suites={}, qwenDigests=MODELS, qwenOptions=OPTIONS, qwenThink=False,
                lunaLimit=128, lunaReasoning="none")
    for suite, (probe, n) in SUITES.items():
        jobs = probe.prepare(n)
        ids = [j["case"] for j in jobs]
        batch = data["suites"][suite] = dict(order=ids, questionsSHA256=local.fingerprint(jobs),
                                             choices={})
        for model in NAMES:
            folder = (full if suite == "graph" else missing) if model == LUNA else (
                store / (local.PREFIX[model] + "-" + suite))
            run = read(folder / "report.json")
            require(run["complete"] is True and run["model"] == model and run["suite"] == suite and
                    run["attempted"] == run["requests"] == 2*n and run["pairs"] == n and
                    list(run["responses"]) == ids, "run incomplete or shuffled")
            if model == LUNA:
                batch["lunaUsage"] = verify_gpt(folder, suite, run, jobs, first)
            else:
                verify_local(run, model, jobs)
            values = [run["responses"][k]["answer"] for k in ids]
            require(probe.score(decode(jobs, values)) == run["metrics"], "score mismatch")
            batch["choices"][model] = values
    data["summary"] = replay(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, metavar="NEW_FILE")
    parser.add_argument("--store", type=Path, default=local.ROOT)
    parser.add_argument("--probe", type=Path)
    parser.add_argument("--graph", type=Path)
    parser.add_argument("--missing", type=Path)
    args = parser.parse_args()
    if args.export:
        if not all([args.probe, args.graph, args.missing]):
            parser.error("export needs three GPT directories")
        data = export(args.store, args.probe, args.graph, args.missing)
        with args.export.open("x", encoding="utf8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
    else:
        data = read(DATA)
    result = replay(data)
    require(result == data["summary"], "published metrics differ from replay")
    for suite in SUITES:
        for name, score in result[suite].items():
            print(suite, name, score["correct"], "/", score["n"])
    print(json.dumps(result["cost"], indent=2))


if __name__ == "__main__":
    main()
