"""Offline graph09 replay. Only messages and format are model inputs.

The case key is local bookkeeping. Submit each question in a fresh context.
Keep both members of each selected pair, including None for failed requests.
"""
from collections.abc import Mapping
from copy import deepcopy
from hashlib import sha256
import json
import random

from trial_graph import LOCK, canonical, encode, question
from answer_scale import state_for
from pairs_graph import generate
from score_graph import verify_pair
from score_scale import metrics

# Public graph09/paired.json stamp. Accept CRLF checkouts of the same manifest.
_FREEZE = "7148b7f53465e17922b0daee9aa875c58fcaf97173d03f2aeec8c297f234af59"
_TASKS = ("address", "out", "ce")


def _verified():
    raw = LOCK.read_bytes().replace(b"\r\n", b"\n")
    if sha256(raw).hexdigest() != _FREEZE:
        raise ValueError("unrecognized graph09 freeze")
    lock = json.loads(raw)
    cases = generate(False)
    if len(cases) != 48 or cases.keys() != lock["cases"].keys():
        raise ValueError("graph09 case set changed")
    if canonical({k: y for k, (_, _, y) in cases.items()}) != lock["labels"]:
        raise ValueError("graph09 labels changed")
    jobs = {}
    for k, (board, scenario, _) in cases.items():
        blob = encode(dict(board=board, scenario=scenario))
        if sha256(blob).hexdigest() != lock["inputs"][k + ".json"]:
            raise ValueError(f"input changed for {k}")
        req = question(board, scenario)
        if canonical(req) != lock["cases"][k]["requestHash"]:
            raise ValueError(f"request changed for {k}")
        # The legacy schema can refer to shared mutable vocabulary lists.
        jobs[k] = deepcopy(dict(case=k, messages=req["messages"], format=req["format"]))
    return cases, jobs


def prepare(pairs=1):
    """Return a reproducible, task-balanced prefix of the public 24 pairs."""
    if type(pairs) is not int or not 1 <= pairs <= 24:
        raise ValueError("pairs must be an integer from 1 to 24")
    cases, jobs = _verified()
    groups = {task: [] for task in _TASKS}
    for k in sorted(cases):
        if k.endswith("a"):
            groups[cases[k][1]["task"]].append(k[:-1])
    rng = random.Random(42)
    for group in groups.values():
        rng.shuffle(group)
    # Give both A and B equal opportunities to be first within every task.
    orders = {}
    for task in _TASKS:
        orders[task] = ["ab", "ba"] * 4
        rng.shuffle(orders[task])
    result = []
    for i in range(pairs):
        turn, task_idx = divmod(i, len(_TASKS))
        task = _TASKS[task_idx]
        prefix = groups[task][turn]
        result.extend(jobs[prefix + side] for side in orders[task][turn])
    return result


def _unique(items):
    obj = dict(items)
    if len(items) != len(obj):
        raise ValueError("duplicate JSON key")
    return obj


def _decode(task, raw, schema):
    if not isinstance(raw, str):
        return "invalid"
    try:
        obj = json.loads(raw, object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        return "invalid"
    if not isinstance(obj, dict) or set(obj) != {"answer"}:
        return "invalid"
    value = obj["answer"]
    if not isinstance(value, str) or value not in schema["properties"]["answer"]["enum"]:
        return "invalid"
    return state_for(task, value)


def _summary(rows):
    result = metrics(rows)
    normal = len(rows) - result["defects"]
    pairs = len(rows) // 2
    flips = sum(a["correct"] and b["correct"] for a, b in zip(rows[::2], rows[1::2], strict=True))
    return dict(**result, normal=normal, falsePositiveRate=round(result["falseAlerts"] / normal, 5),
                pairs=pairs, flips=flips, pairAccuracy=round(flips / pairs, 5),
                invalid=sum(r["answer"] == "invalid" for r in rows),
                missing=sum(r["missing"] for r in rows),
                unknown=sum(r["answer"] == "unknown" for r in rows))


def score(answers):
    """Score raw JSON texts keyed by case. Invalid includes missing (None).

    Pending includes invalid and explicit unknown. Both remain in denominators.
    Rates are fractions. Every represented pair must have both a and b keys.
    """
    if not isinstance(answers, Mapping) or not answers:
        raise ValueError("expected a nonempty mapping of case to JSON text or None")
    cases, jobs = _verified()
    if not set(answers).issubset(cases):
        raise ValueError("unrecognized graph09 case")
    rows = []
    for pair in sorted({k[:-1] for k in answers}):
        keys = (pair + "a", pair + "b")
        if not all(k in answers for k in keys):
            raise ValueError(f"incomplete pair {pair}, use None for a failed request")
        verify_pair(*(cases[k] for k in keys))
        for k in keys:
            _, scenario, label = cases[k]
            task = scenario["task"]
            value = _decode(task, answers[k], jobs[k]["format"])
            truth = label["expected"][scenario["ref"]]
            pending = value in ("unknown", "invalid")
            rows.append(dict(task=task, answer=value, correct=value == truth,
                             fault=truth != label["target"], missing=answers[k] is None,
                             pending=pending, alert=not pending and value != label["target"]))
    groups = {task: [r for r in rows if r["task"] == task] for task in _TASKS}
    return dict(**_summary(rows), byTask={t: _summary(group) for t, group in groups.items() if group})


def corrected_baselines():
    """Read the erratum, never the uncorrected CE counts in paired.json."""
    raw = LOCK.with_name("ce_corrected.json").read_bytes().replace(b"\r\n", b"\n")
    if sha256(raw).hexdigest() != "d51bcdd7f864b2261bae6a901a433d993a9b8a42259d505a0d2f6f8108ce84dd":
        raise ValueError("check corrected Qwen baselines")
    return {k: v["after"] for k, v in json.loads(raw)["graph09"]["models"].items()}


def differences(metrics, baselines):
    """Full public task only. Positive false-positive deltas mean MORE false alerts."""
    if (metrics["n"], metrics["defects"], metrics["normal"], metrics["pairs"]) != (48, 24, 24, 24):
        raise ValueError("a full 24-pair run is required for comparison")
    result = {}
    for model, row in baselines.items():
        target = row["target"]
        result[model] = {
            "accuracy": round(100 * (metrics["correct"] - target["correct"]) / 48, 2),
            "recall": round(100 * (metrics["hits"] - target["hits"]) / 24, 2),
            "falsePositiveRate": round(100 * (metrics["falseAlerts"] - target["falseAlerts"]) / 24, 2),
            "pairAccuracy": round(100 * (metrics["flips"] - row["flips"]) / 24, 2),
        }
    return result
