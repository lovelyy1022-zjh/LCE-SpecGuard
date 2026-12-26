"""Offline accounting tests. The original probe tests independently solve the prompts."""
import json

import pytest

if __package__:
    from . import missing_probe as probe
    from .missing_metrics import metrics
else:
    import missing_probe as probe
    from missing_metrics import metrics


def raw(value):
    return json.dumps({"answer": value})


def perfect():
    return {key: raw(row[-1]) for key, row in probe._cases().items()}


def category(name):
    return [key for key, row in probe._cases().items() if row[2] == name]


def test_correct_including_whole_pairs_and_denominators():
    answers = perfect()
    report = metrics(answers)
    assert report["correct"] == report["n"] == 24 and report["accuracy"] == 1
    assert report["pairs"] == report["flips"] == 12 and report["pairAccuracy"] == 1
    m, r = report["byTask"]["missing"], report["byTask"]["multi"]
    assert m["unique"]["recovered"] == m["unique"]["n"] == 6
    assert m["defer"]["retained"] == m["defer"]["n"] == 6
    assert m["unique"]["recoveryRate"] == m["defer"]["retentionRate"] == 1
    assert m["wrongSelection"] == m["unique"]["overRetained"] == 0
    assert "falsePositiveRate" not in m and "falsePositiveRate" not in report
    assert r["hits"] == r["passes"] == r["positives"] == r["negatives"] == 6
    assert r["recall"] == r["passRate"] == 1
    assert r["falsePositiveRate"] == r["misses"] == r["invalid"] == 0
    assert metrics(dict(reversed(list(answers.items())))) == report


def test_every_valid_choice_wrong():
    answers = {}
    for key, (_, task, _, truth) in probe._cases().items():
        choices = ("A", "B") if task == "missing" else ("残留", "通过")
        answers[key] = raw(next(choice for choice in choices if choice != truth))
    report = metrics(answers)
    m, r = report["byTask"]["missing"], report["byTask"]["multi"]
    assert report["accuracy"] == report["flips"] == report["invalid"] == 0
    assert m["wrongSelection"] == 12
    assert m["unique"]["wrongSelection"] == m["defer"]["wrongSelection"] == 6
    assert r["misses"] == r["falseAlerts"] == 6
    assert r["falsePositiveRate"] == 1 and r["recall"] == r["passes"] == 0


def test_invalid_is_not_an_explicit_choice():
    failures = (None, "", "{}", '{"answer":"A","answer":"A"}',
                '[["answer","残留"]]', '{"answer":"通过","confidence":1}')
    answers = {key: failures[i % 6] for i, key in enumerate(perfect())}
    report = metrics(answers)
    m, r = report["byTask"]["missing"], report["byTask"]["multi"]
    assert report["missing"] == 4 and report["invalid"] == 24
    assert report["correct"] == report["flips"] == 0
    assert m["unique"]["invalid"] == m["defer"]["invalid"] == 6
    assert m["wrongSelection"] == m["unique"]["overRetained"] == 0
    assert r["invalidPositive"] == r["invalidNegative"] == r["undetected"] == 6
    assert r["falseAlerts"] == r["misses"] == r["hits"] == r["passes"] == 0
    assert r["falsePositiveRate"] == r["recall"] == r["passRate"] == 0


def test_mixed_failures_and_over_retention():
    answers = perfect()
    primary = category("primary")
    clean = category("pass")
    answers[primary[0]] = None
    answers[primary[1]] = raw("通过")
    answers[clean[0]] = raw("残留")
    answers[clean[1]] = raw("A")
    answers[category("unique")[0]] = raw("保留")
    answers[category("ambiguous")[0]] = raw("B")
    report = metrics(answers)
    m, r = report["byTask"]["missing"], report["byTask"]["multi"]
    assert report["correct"] == 18 and report["accuracy"] == .75
    assert m["unique"]["overRetained"] == m["wrongSelection"] == 1
    assert m["unique"]["recoveryRate"] == m["defer"]["retentionRate"] == .83333
    assert m["defer"]["byCategory"]["ambiguous"]["retained"] == 2
    assert m["defer"]["byCategory"]["none"]["retained"] == 3
    assert r["positives"] == r["negatives"] == 6
    assert r["recall"] == r["passRate"] == .66667
    assert r["misses"] == r["invalidPositive"] == r["invalidNegative"] == 1
    assert r["undetected"] == 2 and r["falsePositiveRate"] == .16667
    assert report["pairAccuracy"] == probe.score(answers)["pairAccuracy"]


def test_full_exact_keyset_required_even_for_complete_subpairs():
    answers = perfect()
    shorter = {k: answers[k] for k in [j["case"] for j in probe.prepare(11)]}
    bad = dict(answers)
    bad["wrong"] = bad.pop(next(iter(bad)))
    for sample in (None, [], {}, shorter, bad, dict(answers, extra=None)):
        with pytest.raises(ValueError):
            metrics(sample)
