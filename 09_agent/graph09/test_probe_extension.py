"""A verified two-job run is a fixed prefix, never an extra pair in the score."""
import json

import pytest

import gpt_probe as probe
from probe_cost import estimate


@pytest.fixture
def run(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setenv("LCE_GPT_API_KEY", "TEST_ONLY_VALUE")
    monkeypatch.setattr(probe, "HTTPSConnection", lambda *a, **k: pytest.fail("unexpected socket"))

    def mock(endpoint, body, secret):
        calls.append(body)
        return dict(model="test-snapshot",
                    choices=[dict(finish_reason="stop", message={"content": '{"answer":"未知"}'})],
                    usage=dict(prompt_tokens=100, completion_tokens=10))
    monkeypatch.setattr(probe, "post", mock)
    args = dict(base="https://test.invalid/v1", model="test", out=tmp_path / "first",
                cap=2, send=True)
    first = probe.run(**args)
    assert first["complete"] and first["newAttempts"] == 2
    args.update(pairs=24, reuse_probe=args["out"], out=tmp_path / "next", cap=46)
    return args, calls


def test_no_duplicate_cost_or_answers(run, monkeypatch):
    args, calls = run
    with monkeypatch.context() as m:
        m.delenv("LCE_GPT_API_KEY")
        plan = probe.run(**{**args, "send": False})
        assert plan["attempted"] == 0 and plan["plannedNewRequests"] == 46
        assert not args["out"].exists() and len(calls) == 2
    result = probe.run(**args)
    assert result["attempted"] == 48 and result["newAttempts"] == 46
    assert result["metrics"]["n"] == 48 and result["metrics"]["unknown"] == 48
    assert result["reportedModel"] == "test-snapshot"
    assert calls == [probe.payload(j, "test", 128) for j in probe.prepare(24)]
    assert estimate(result, 1, 10)["estimatedSpentUSD"] == "0.0096"
    assert len(list(args["out"].glob("*.json"))) == 50


@pytest.mark.parametrize("change", ["host", "path", "port", "limit", "model", "cap", "pairs", "suite",
                                     "report", "job", "metrics", "status", "usage", "plan"])
def test_no_fallback_to_paid_requests(run, change):
    args, calls = run
    changes = {"host": {"base": "https://other.invalid/v1"},
               "path": {"base": "https://test.invalid/v2"},
               "port": {"base": "https://test.invalid:444/v1"},
               "limit": {"limit": 64}, "model": {"model": "next"}, "cap": {"cap": 45},
               "pairs": {"pairs": 2}, "suite": {"suite": "missing"}}
    if change in changes:
        args.update(changes[change])
    else:
        name = {"plan": "plan", "job": probe.prepare()[0]["case"]}.get(change, "report")
        path = args["reuse_probe"] / (name + ".json")
        record = json.loads(path.read_bytes())
        if change == "job":
            record["answer"] = "0x76"
        elif change == "metrics":
            record["metrics"]["n"] += 1
        elif change == "status":
            record["complete"] = False
        elif change == "usage":
            record["completionTokens"] += 1
        else:
            record["planSHA256"] = "changed"
        path.write_text(json.dumps(record), encoding="utf8")
    with pytest.raises(ValueError):
        probe.run(**args)
    assert len(calls) == 2 and not args["out"].exists()


def test_model_changes_after_probe(run, monkeypatch):
    args, calls = run
    original = probe.post

    def drift(*a):
        return dict(original(*a), model="next-snapshot")
    monkeypatch.setattr(probe, "post", drift)
    report = probe.run(**args)
    assert not report["complete"] and "metrics" not in report
    assert report["attempted"] == 3 and report["newAttempts"] == 1 and len(calls) == 3
    assert estimate(report, 1, 10)["estimatedSpentUSD"] is None


@pytest.mark.parametrize("base", ["https://x.invalid/v1/chat/completions/",
                                  "https://x.invalid:0", "https://x.invalid/../v1"])
def test_base_address_rejects_full_endpoint_and_invalid_paths(base):
    with pytest.raises(ValueError):
        probe.target(base)


def test_synthetic_missing_workflow(tmp_path, monkeypatch):
    monkeypatch.setenv("LCE_GPT_API_KEY", "TEST_ONLY_VALUE")
    calls = []

    def mock(endpoint, body, secret):
        job = json.loads(body)
        assert set(job) == {"messages", "model", "response_format", "max_completion_tokens", "stream"}
        assert secret.encode() not in body
        choices = job["response_format"]["json_schema"]["schema"]["properties"]["answer"]["enum"]
        calls.append(choices)
        return dict(model="test-v1",
                    choices=[dict(finish_reason="stop", message=dict(content=json.dumps({"answer": choices[-1]})))],
                    usage=dict(prompt_tokens=100, completion_tokens=10))
    monkeypatch.setattr(probe, "post", mock)
    report = probe.run(pairs=12, suite="missing", base="https://test.invalid/v1.0",
                       model="test:version", send=True, cap=24, out=tmp_path/"dev")
    assert report["metrics"]["correct"] == 12 and report["metrics"]["flips"] == 0
    assert len(calls) == 24 and report["complete"] and "deltaPercentagePoints" not in report
    assert report["metrics"]["byTask"]["missing"]["n"] == 12
    assert report["metrics"]["byTask"]["multi"]["n"] == 12
