"""Run the two fixed Qwen3 checkpoints against the synthetic probes on local Ollama."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import time

import gpt_compare
from scale import api, check, MODELS, OPTIONS

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1] / "artifacts" / "gpt-local"
sys.path.insert(0, str(HERE.parent / "witness09"))
try:
    import missing_probe
finally:
    sys.path.pop(0)

SUITES = {"missing": (missing_probe, 12), "graph": (gpt_compare, 24)}
PREFIX = {"qwen3:1.7b": "Qwen17", "qwen3:4b": "Qwen4"}


def fingerprint(obj):
    return sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                             allow_nan=False).encode()).hexdigest()


def parse(reply, model, job):
    usage = {}
    for src, key in (("prompt_eval_count", "prompt_tokens"), ("eval_count", "completion_tokens")):
        value = reply.get(src)
        usage[key] = value if type(value) is int and value >= 0 else None
    result = dict(answer=None, **usage)
    if reply.get("model") != model or reply.get("done") is not True or reply.get("done_reason") != "stop":
        return dict(result, issue="model-or-stop")
    try:
        content = reply["message"]["content"]
        if not isinstance(content, str):
            raise ValueError
        obj = json.loads(content, object_pairs_hook=gpt_compare._unique)
        if not isinstance(obj, dict) or set(obj) != {"answer"} or obj["answer"] not in (
                job["format"]["properties"]["answer"]["enum"]):
            raise ValueError
    except (KeyError, TypeError, ValueError, RecursionError):
        return dict(result, issue="invalid-answer")
    result["answer"] = obj["answer"]
    return result


def save(folder, data):
    tmp = folder / "report.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(folder / "report.json")


def run(suite, model):
    probe, pairs = SUITES[suite]
    jobs = probe.prepare(pairs)
    digest = check(model)
    if digest != MODELS[model]:
        raise ValueError("unexpected local checkpoint")
    version = api("version")["version"]
    folder = ROOT / (PREFIX[model] + "-" + suite)
    folder.mkdir(parents=True, exist_ok=False)
    report = dict(mode="local", suite=suite, model=model, digest=digest, ollamaVersion=version,
                  think=False, options=OPTIONS, complete=False, attempted=0, pairs=pairs,
                  requests=len(jobs), questionsSHA256=fingerprint(jobs), responses={})
    save(folder, report)
    print(folder.name, "started", len(jobs), flush=True)
    answers = {}
    start = time.monotonic()
    for job in jobs:
        key = job["case"]
        req = dict(model=model, messages=job["messages"], format=job["format"],
                   options=OPTIONS, think=False, stream=False, keep_alive="5m")
        t0 = time.monotonic()
        try:
            reply = api("chat", req)
            row = parse(reply, model, job)
        except Exception as exc:
            row = dict(answer=None, issue=type(exc).__name__, prompt_tokens=None, completion_tokens=None)
        row.update(seconds=round(time.monotonic() - t0, 4), questionSHA256=fingerprint(job))
        report["responses"][key] = row
        answers[key] = (json.dumps({"answer": row["answer"]}, ensure_ascii=False)
                        if row["answer"] is not None else None)
        report["attempted"] += 1
        report["seconds"] = round(time.monotonic() - start, 4)
        save(folder, report)
        print(folder.name, report["attempted"], row.get("issue", "ok"), row["seconds"], flush=True)
    if check(model) != digest or fingerprint(probe.prepare(pairs)) != report["questionsSHA256"]:
        raise ValueError("model or question drift")
    report.update(complete=True, metrics=probe.score(answers))
    save(folder, report)
    print(folder.name, report["metrics"], flush=True)
    return report


if __name__ == "__main__":
    for suite_name in SUITES:
        for tag in PREFIX:
            run(suite_name, tag)
