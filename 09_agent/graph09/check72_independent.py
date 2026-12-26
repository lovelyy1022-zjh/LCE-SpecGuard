"""Independent counts on ordered public choices. No model, solver or scorer calls."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

from gpt_compare import prepare as graph_questions
from pairs_graph import generate

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "witness09"))
try:
    import missing_probe
finally:
    sys.path.pop(0)

# Hash of the ordered prompts, local case IDs and schemas, excluding all answers.
_BATCH = {
    "graph": "f50e2da825596710005549e988e8512a12b1258f557540578a65a57107eb96ea",
    "missing": "7b81d1795c673cee01e600cbdfbeacc74454084ee2dc51b1a4b11da9a14b0621",
}
# Translate ground truth by meaning, independently of the production decoder.
_DISPLAY = {"low": "低", "high": "高", "disabled": "禁止", "enabled": "允许",
            "0x76": "0x76", "0x77": "0x77"}


def _labels(suite):
    if suite == "graph":
        jobs = graph_questions(24)
        labels = {}
        for key, (_, context, label) in generate(False).items():
            state = label["expected"][context["ref"]]
            labels[key] = (_DISPLAY[state], "fault" if state != label["target"] else "normal")
        balance = {"fault": 24, "normal": 24}
    else:
        jobs = missing_probe.prepare(12)
        labels = {k: (expected, category) for k, (_, _, category, expected)
                  in missing_probe._cases().items()}
        balance = {"unique": 6, "ambiguous": 3, "none": 3, "primary": 3, "secondary": 3, "pass": 6}
    encoded = json.dumps(jobs, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    if sha256(encoded).hexdigest() != _BATCH[suite]:
        raise ValueError("unexpected question set or order")
    if Counter(category for _, category in labels.values()) != balance:
        raise ValueError("label counts changed")
    return jobs, labels


def score(suite, choices):
    """Count the entire suite. None and 未知 never imply a correct choice or a warning."""
    if suite not in ("graph", "missing") or not isinstance(choices, list):
        raise ValueError("expected graph or missing and a list of choices")
    if len(choices) != (48 if suite == "graph" else 24):
        raise ValueError("incomplete suite, use None for unanswered questions")
    jobs, labels = _labels(suite)
    pairs = Counter()
    result = dict(n=len(jobs), correct=0, flips=0, hits=0, defects=0, normal=0, falseAlerts=0)
    if suite == "graph":
        result.update(pending=0)
    else:
        result.update(uniqueCorrect=0, deferredCorrect=0, multiCorrect=0)
    for job, value in zip(jobs, choices, strict=True):
        key = job["case"]
        expected, kind = labels[key]
        options = job["format"]["properties"]["answer"]["enum"]
        pending = value is None or value == "未知"
        if not pending and (not isinstance(value, str) or value not in options):
            raise ValueError("unexpected answer for " + key)
        correct = not pending and value == expected
        result["correct"] += correct
        pairs[key[:-1]] += correct
        if suite == "graph":
            result["pending"] += pending
            positive = kind == "fault"
            alert = not pending and not correct
        elif kind in ("unique", "ambiguous", "none"):
            field = "uniqueCorrect" if kind == "unique" else "deferredCorrect"
            result[field] += correct
            continue  # Missing-component cases have no clean-board controls.
        else:
            result["multiCorrect"] += correct
            positive = kind in ("primary", "secondary")
            alert = value == "残留"
        result["defects"] += positive
        result["normal"] += not positive
        result["hits"] += positive and correct
        result["falseAlerts"] += not positive and alert
    result["flips"] = sum(n == 2 for n in pairs.values())
    return result
