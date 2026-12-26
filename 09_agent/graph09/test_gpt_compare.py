"""Offline contract tests. Labels are used only for constructing test answers."""
from collections import Counter
import json
import socket

import pytest

import gpt_compare as compare
from pairs_graph import generate
from trial_graph import LOCK, canonical, question, read

CASES = generate(False)
TEXT = {"0x76": "0x76", "0x77": "0x77", "high": "高", "low": "低",
        "enabled": "允许", "disabled": "禁止"}


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny(*args, **kwargs):
        pytest.fail("network access")
    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket, "getaddrinfo", deny)


def test_all_public_requests_and_order():
    jobs = compare.prepare(24)
    assert compare.prepare() == jobs[:2]
    assert compare.prepare(5) == jobs[:10]
    assert len(jobs) == len(CASES) == 48
    assert {x["case"] for x in jobs} == CASES.keys()
    lock = read(LOCK)
    tasks, first = [], Counter()
    for a, b in zip(jobs[::2], jobs[1::2], strict=True):
        ka, kb = a["case"], b["case"]
        assert ka[:-1] == kb[:-1]
        task = CASES[ka][1]["task"]
        tasks.append(task)
        first[task, ka[-1]] += 1
    assert tasks == ["address", "out", "ce"] * 8
    assert len(first) == 6 and set(first.values()) == {4}
    for item in jobs:
        k = item["case"]
        req = question(*CASES[k][:2])
        assert canonical(req) == lock["cases"][k]["requestHash"]
        assert item == dict(case=k, messages=req["messages"], format=req["format"])
        assert [m["role"] for m in item["messages"]] == ["user"]
    jobs[0]["format"]["properties"]["answer"]["enum"].clear()
    assert compare.prepare()[0]["format"]["properties"]["answer"]["enum"]


def test_changed_request_refused_even_if_not_selected(monkeypatch):
    def changed(board, scenario):
        req = question(board, scenario)
        if scenario["task"] == "ce":
            req["messages"][0]["content"] += "!"
        return req
    monkeypatch.setattr(compare, "question", changed)
    with pytest.raises(ValueError, match="request changed"):
        compare.prepare()


@pytest.mark.parametrize("count", [0, -1, 25, True, 1.0, "1", None])
def test_pair_bounds(count):
    with pytest.raises(ValueError):
        compare.prepare(count)


def test_true_states_and_inverted_ce():
    answers = {}
    for k, (_, scenario, y) in reversed(CASES.items()):
        truth = y["expected"][scenario["ref"]]
        answers[k] = json.dumps({"answer": TEXT[truth]})
    out = compare.score(answers)
    assert (out["correct"], out["hits"], out["flips"]) == (48, 24, 24)
    assert out["normal"] == out["defects"] == 24
    assert out["accuracy"] == out["recall"] == out["pairAccuracy"] == 1
    assert out["pending"] == out["invalid"] == out["falseAlerts"] == 0
    assert set(out["byTask"]) == {"address", "out", "ce"}
    assert all(x["flips"] == 8 for x in out["byTask"].values())
    ce = {k: json.dumps({"answer": "禁止" if json.loads(v)["answer"] == "允许" else "允许"})
          for k, v in answers.items() if CASES[k][1]["task"] == "ce"}
    out = compare.score(ce)
    assert out["correct"] == out["hits"] == out["flips"] == out["invalid"] == 0
    assert out["falseAlerts"] == out["normal"] == 8
    assert out["falsePositiveRate"] == 1


def test_invalid_and_missing_keep_denominators():
    bad = [None, "", [], {"answer": "0x76"}, "null", "{}", "[]", "NaN", "not json",
           '{"answer":"0x76","answer":"0x76"}', r'{"answer":"0x76","\u0061nswer":"0x77"}',
           '{"answer":false}', '{"answer":"0x76","extra":true}', '{"answer":"0x76"}{}',
           '{"answer":"0x76"} trailing', '{"answer":"允许"}']
    keys = [k for k, (_, s, _) in CASES.items() if s["task"] == "address"]
    out = compare.score(dict(zip(keys, bad, strict=True)))
    assert out["pending"] == out["invalid"] == out["n"] == 16
    assert out["missing"] == 1 and out["unknown"] == 0
    assert out["correct"] == out["hits"] == out["falseAlerts"] == 0
    assert out["missed"] == out["pairs"] == 8
    out = compare.score({k: '{"answer":"未知"}' for k in keys})
    assert out["invalid"] == out["missing"] == out["flips"] == 0
    assert out["unknown"] == out["pending"] == 16
    assert out["recall"] == out["accuracy"] == out["pairAccuracy"] == 0


@pytest.mark.parametrize("responses", [None, {}, [], {"g01a": None},
                                       {"g01a": None, "g02b": None},
                                       {"g01a": None, "g01b": None, "g25a": None, "g25b": None}])
def test_incomplete_or_foreign_cases(responses):
    with pytest.raises(ValueError):
        compare.score(responses)
