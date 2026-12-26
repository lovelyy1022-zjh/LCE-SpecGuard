"""Offline replay and error/permission regressions for the reasoning experiment."""
from copy import deepcopy
from hashlib import sha256
import json

import pytest

import compare_reason72 as study
import reason72 as trial


@pytest.fixture(autouse=True)
def no_live_traffic(monkeypatch):
    monkeypatch.setattr(trial.api, "connection", lambda *a: pytest.fail("network forbidden"))
    monkeypatch.delenv("LCE_GPT_API_KEY", raising=False)


def sample(answer="0x76"):
    return dict(model=trial.MODEL, service_tier="default",
                usage=dict(prompt_tokens=101, completion_tokens=20, total_tokens=121,
                           prompt_tokens_details=dict(cached_tokens=0, cache_write_tokens=0),
                           completion_tokens_details=dict(reasoning_tokens=12)),
                choices=[dict(finish_reason="stop", message=dict(content=json.dumps({"answer": answer})))])


def test_same_questions_and_no_answer_key():
    jobs = trial.questions()
    assert len(jobs) == 72
    for _, job in jobs:
        req = json.loads(trial.body(job))
        assert set(req) == {"model", "messages", "response_format", "reasoning_effort",
                            "max_completion_tokens", "stream", "prompt_cache_options"}
        assert req["messages"] == job["messages"]
        assert req["response_format"]["json_schema"]["schema"] == job["format"]
        assert req["reasoning_effort"] == "medium" and req["max_completion_tokens"] == 3072
    plan = trial.run()
    assert plan["remaining"] == 72 and plan["done"] == 0
    assert plan["requestSHA256"] == "e13801795e4bd5dbb89e941c1b0611bafc9d379b52889f017f5b7cfa316491f8"


def test_charges_are_metered_once():
    item = trial.extract(sample(), trial.questions()[0][1])
    assert item["state"] == "ok" and item["answer"] == "0x76"
    # Reasoning is included in the 20 completion tokens, even when nonzero.
    assert trial.cost([item["usage"]])["usd"] == "0.00040200"
    assert trial.cost([dict(item["usage"], cached=10, write=2)])["usd"] == "0.00038400"
    for invalid in (dict(reasoning=21), dict(cached=20, write=90), dict(prompt=-5), dict(prompt=True)):
        with pytest.raises(ValueError):
            trial.cost([dict(item["usage"], **invalid)])


def test_reject_changed_model_and_preserve_charge_for_invalid_output():
    job = trial.questions()[0][1]
    for change in (dict(model="other"), dict(service_tier="fast")):
        with pytest.raises(ValueError):
            trial.extract(dict(sample(), **change), job)
    item = trial.extract(sample("not an option"), job)
    assert item["state"] == "invalid" and item["answer"] is None and item["usage"]["reasoning"] == 12


def test_cap_and_single_use_receipts(tmp_path, monkeypatch):
    seen = []

    def fake(payload, key):
        assert key.encode() not in payload
        seen.append(payload)
        return sample()
    monkeypatch.setattr(trial, "send_once", fake)
    monkeypatch.setenv("LCE_GPT_API_KEY", "offline-fake-test")
    for bad in (0, 73, True):
        with pytest.raises(ValueError):
            trial.run(tmp_path, send=True, cap=bad)
    with pytest.raises(ValueError):
        trial.run(tmp_path, send="false", cap=1)
    assert not seen
    assert trial.run(tmp_path, send=True, cap=1)["done"] == 1
    assert trial.run(tmp_path, send=True, cap=1)["done"] == 2
    assert seen == [trial.body(job) for _, job in trial.questions()[:2]]
    assert all(b"offline-fake-test" not in f.read_bytes() for f in tmp_path.iterdir())
    with pytest.raises(ValueError):
        trial.run(tmp_path, send=True, cap=71)
    with pytest.raises(ValueError):
        study.export(tmp_path)
    assert len(seen) == 2


def test_interrupted_call_blocks_retry(tmp_path, monkeypatch):
    seen = []

    def fault(payload, key):
        seen.append(payload)
        raise TimeoutError(key)
    monkeypatch.setattr(trial, "send_once", fault)
    monkeypatch.setenv("LCE_GPT_API_KEY", "fake-test-only")
    with pytest.raises(RuntimeError, match="stopped") as e:
        trial.run(tmp_path, send=True, cap=1)
    assert "fake-test-only" not in str(e.value)
    with pytest.raises(ValueError, match="unresolved"):
        trial.run(tmp_path, send=True, cap=1)
    assert len(seen) == 1


def test_public_replay():
    raw = study.PUBLIC.read_bytes().replace(b"\r\n", b"\n")
    assert sha256(raw).hexdigest() == "109c116c13dd3b6bfb3bff2cc856f20159733a12668a90a008dcd58c35e38c91"
    data = json.loads(raw)
    result = study.rebuild(data)
    assert result["usage"]["total"]["usd"] == "0.03987600"
    assert result["usage"]["callsReportingReasoning"] == 5
    assert result["arms"]["luna"]["totalCorrect"] == 33
    assert result["arms"]["sol"]["totalCorrect"] == 72
    assert result["changedCorrectness"]["missing"] == {"fixed": 0, "broken": 0}
    assert result["arms"]["engine"] == result["arms"]["final"]


@pytest.mark.parametrize("key,value", [("case", "g01a"), ("payloadSHA256", "bad"),
                                       ("sol", "0x77"), ("checks", []), ("reasoning", 10)])
def test_receipt_or_evidence_mutation(key, value):
    data = trial.old.read(study.PUBLIC)
    data["suites"]["graph"]["rows"][0][key] = value
    with pytest.raises(ValueError):
        study.rebuild(data)


def test_apply_same_gate_to_recorded_luna_errors_without_using_labels():
    data = trial.baseline()
    for suite, (provider, count) in trial.old.SUITES.items():
        jobs = provider.prepare(count)
        old = data["suites"][suite]["choices"][trial.old.LUNA]
        checked = [study.solve(suite, job, early)["final"] for job, early in zip(jobs, old, strict=True)]
        rescored = study.grade(suite, jobs, checked)
        assert rescored["correct"] == len(jobs)
        if suite == "missing":
            multi = rescored["byTask"]["multi"]
            assert multi["hits"] == 6 and multi["falseAlerts"] == 0
        # A new requirement outside the grammar cannot be overridden by the model.
        extra = deepcopy(jobs[-1])
        extra["messages"][0]["content"] += "另外还有一条未知支路。"
        assert study.solve(suite, extra, old[-1])["final"] is None
