"""Independent cross-checks against the public 216 answers and synthetic extremes."""
import json
from pathlib import Path
import socket

import pytest

import check72_independent as audit
import gpt_compare
from pairs_graph import generate


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    def deny(*args, **kwargs):
        pytest.fail("unexpected network or original scorer call")
    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket, "getaddrinfo", deny)
    monkeypatch.setattr(gpt_compare, "score", deny)
    monkeypatch.setattr(gpt_compare, "state_for", deny)
    monkeypatch.setattr(audit.missing_probe, "score", deny)


@pytest.mark.parametrize("suite", ["graph", "missing"])
def test_public_comparison(suite):
    data = json.loads(Path(__file__).with_name("luna72.json").read_bytes())
    batch = data["suites"][suite]
    jobs = gpt_compare.prepare(24) if suite == "graph" else audit.missing_probe.prepare(12)
    assert [j["case"] for j in jobs] == batch["order"]
    assert batch["questionsSHA256"] == audit._BATCH[suite]
    assert set(batch["choices"]) == {"gpt-6-luna", "qwen3:1.7b", "qwen3:4b"}
    for model, values in batch["choices"].items():
        result = audit.score(suite, values)
        prior = data["summary"][suite][model]
        if suite == "graph":
            assert result == {k: prior[k] for k in (
                "n", "correct", "hits", "defects", "normal", "falseAlerts", "pending", "flips")}
        else:
            parts, multi = prior["byTask"]["missing"], prior["byTask"]["multi"]
            assert result == dict(n=prior["n"], correct=prior["correct"], flips=prior["flips"],
                                  uniqueCorrect=parts["unique"]["recovered"],
                                  deferredCorrect=parts["defer"]["retained"],
                                  multiCorrect=multi["correct"], hits=multi["hits"],
                                  defects=multi["positives"], normal=multi["negatives"],
                                  falseAlerts=multi["falseAlerts"])


def test_graph_correct_and_reversed_ce():
    names = {"low": "低", "high": "高", "enabled": "允许", "disabled": "禁止",
             "0x76": "0x76", "0x77": "0x77"}
    rows = generate(False)
    values = []
    for job in gpt_compare.prepare(24):
        _, scenario, truth = rows[job["case"]]
        values.append(names[truth["expected"][scenario["ref"]]])
    assert audit.score("graph", values) == dict(
        n=48, correct=48, flips=24, defects=24, normal=24, hits=24, pending=0, falseAlerts=0)
    inverted = [{"允许": "禁止", "禁止": "允许"}.get(v, v) for v in values]
    assert audit.score("graph", inverted) == dict(
        n=48, correct=32, flips=16, defects=24, normal=24, hits=16, pending=0, falseAlerts=8)


def test_missing_perfect_and_all_warn():
    cases = audit.missing_probe._cases()
    jobs = audit.missing_probe.prepare(12)
    answers = [cases[j["case"]][-1] for j in jobs]
    assert audit.score("missing", answers) == dict(
        n=24, correct=24, flips=12, uniqueCorrect=6, deferredCorrect=6,
        multiCorrect=12, hits=6, defects=6, normal=6, falseAlerts=0)
    decisions = ["残留" if x in ("通过", "残留") else "保留" for x in answers]
    assert audit.score("missing", decisions) == dict(
        n=24, correct=12, flips=0, uniqueCorrect=0, deferredCorrect=6,
        multiCorrect=6, hits=6, defects=6, normal=6, falseAlerts=6)


@pytest.mark.parametrize("unknown", ["未知", None])
def test_no_answer_is_neither_hold_nor_alert(unknown):
    assert audit.score("graph", [unknown]*48) == dict(
        n=48, correct=0, flips=0, defects=24, normal=24, hits=0, pending=48, falseAlerts=0)
    assert audit.score("missing", [unknown]*24) == dict(
        n=24, correct=0, flips=0, uniqueCorrect=0, deferredCorrect=0,
        multiCorrect=0, hits=0, defects=6, normal=6, falseAlerts=0)


@pytest.mark.parametrize("suite,values", [
    ("graph", [None]*47), ("graph", ["通过"]*48), ("missing", [None]*25),
    ("missing", ["允许"]*24), ("other", []), ("graph", (None,)*48)])
def test_wrong_scope_or_vocabulary(suite, values):
    with pytest.raises(ValueError):
        audit.score(suite, values)
