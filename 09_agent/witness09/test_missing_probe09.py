"""Check arithmetic independently from the rendered job, without consulting labels."""
from collections import Counter
import json
import re
import pytest

from missing_probe import prepare, score


def solve(job):
    text = job["messages"][0]["content"]
    lo, hi = map(int, re.search(r"\[(\d+), (\d+)\]", text).groups())

    def valid(r):
        if "空载" in text:
            return lo*(r+10000) <= 30000000 <= hi*(r+10000)
        if "恒流" in text:
            return lo*10 <= 33000-r <= hi*10
        assert "时间常数" in text
        return lo*100 <= r <= hi*100

    if "候选" in text:
        options = re.findall(r"([ABC]) 为 (\d+) Ω", text)
        assert len(options) == 3
        feasible = [k for k, r in options if valid(int(r))]
        return feasible[0] if len(feasible)==1 else "保留"
    r, aux = map(int, re.search(r"R 为 (\d+) Ω.*电源经 (\d+) Ω", text).groups())
    return "通过" if valid(r) and 1500*aux <= 4000000 <= 2500*aux else "残留"


def test_blind_jobs_and_independent_arithmetic():
    jobs = prepare()
    assert len(jobs) == len({j["case"] for j in jobs}) == 24
    assert all(set(j)=={"case","messages","format"} and j["case"] not in str(j["messages"]) for j in jobs)
    labels = {j["case"]:solve(j) for j in jobs}
    assert Counter(labels.values()) == {"A":2,"B":2,"C":2,"保留":6,"通过":6,"残留":6}
    assert all(labels[a["case"]] != labels[b["case"]] for a,b in zip(jobs[::2],jobs[1::2]))
    assert sum(labels[j["case"]] == "通过" for j in jobs[::2]) == 3
    assert sum(labels[j["case"]] == "保留" for j in jobs[::2]) == 3
    result = score({k:json.dumps({"answer":v}) for k,v in labels.items()})
    assert result["correct"] == 24 and result["flips"] == 12
    assert result["byTask"]["missing"]["n"] == result["byTask"]["multi"]["n"] == 12
    jobs[0]["format"]["properties"]["answer"]["enum"].clear()
    assert prepare(1)[0]["format"]["properties"]["answer"]["enum"]


def test_incomplete_invalid_and_wrong_answers():
    a,b = prepare(1)
    p,q = a["case"], b["case"]
    with pytest.raises(ValueError):
        score({p:None})
    with pytest.raises(ValueError):
        prepare(True)
    for raw in ('{"answer":"A","answer":"A"}', '[["answer","A"]]', '{}', '{"answer":"通过"}'):
        result = score({p:raw, q:None})
        assert result["invalid"] == 2 and result["missing"] == 1 and result["correct"] == 0
    swapped = score({p:json.dumps({"answer":solve(b)}), q:json.dumps({"answer":solve(a)})})
    assert swapped["correct"] == swapped["invalid"] == 0
