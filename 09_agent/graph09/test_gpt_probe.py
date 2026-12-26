"""No paid service, credentials or real project inputs required."""
import json
import pytest
import gpt_probe as p


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def blocked(*args, **kwargs):
        pytest.fail("unexpected connection")
    monkeypatch.setattr(p, "HTTPSConnection", blocked)
    monkeypatch.setenv("LCE_GPT_API_KEY", "fixture-test-only")


def config(out):
    return dict(send=True, base="https://example.invalid/v1", model="test-model", cap=2, out=out)


def reply(answer):
    return dict(model="test-model-v1", choices=[dict(finish_reason="stop", message=dict(content=answer))],
                usage=dict(prompt_tokens=17, completion_tokens=9))


def test_dry(monkeypatch):
    monkeypatch.delenv("LCE_GPT_API_KEY")
    plan = p.run(pairs=24)
    assert plan['requests'] == 48 and plan['attempted'] == 0 and 'metrics' not in plan
    assert p.run()['requests'] == 2


@pytest.mark.parametrize("bad", ["http://service/v1", "https://someone@service/v1",
                                  "https://service/v1?key=x", "https://service/#x"])
def test_https_required(tmp_path, bad):
    args = config(tmp_path/"r")
    args["base"] = bad
    with pytest.raises(ValueError):
        p.run(**args)


def test_zero_requests_on_invalid_budget_or_missing_key(tmp_path, monkeypatch):
    args = config(tmp_path/"r")
    with pytest.raises(ValueError):
        p.run(pairs=2, **args)
    monkeypatch.delenv("LCE_GPT_API_KEY")
    with pytest.raises(ValueError):
        p.run(**args)
    assert not args["out"].exists()


def test_paired(tmp_path, monkeypatch):
    args = config(tmp_path/"r")
    seen = []
    def mock(endpoint, body, secret):
        data = json.loads(body)
        assert endpoint == ("example.invalid", 443, "/v1/chat/completions")
        assert set(data) == {"model","messages","max_completion_tokens","stream","response_format"}
        assert data["messages"] == p.prepare()[len(seen)]["messages"]
        assert secret.encode() not in body
        seen.append(body)
        return reply('{"answer":"未知"}')
    monkeypatch.setattr(p, "post", mock)
    report = p.run(**args)
    assert report["complete"] and len(seen) == 2
    assert report["reportedModel"] == "test-model-v1"
    assert "deltaPercentagePoints" not in report
    assert report["metrics"]["unknown"] == 2 and not report["metrics"]["correct"]
    assert report["completionTokens"] == 18 and report["promptTokens"] == 34
    with pytest.raises(FileExistsError):
        p.run(**args)
    assert len(seen) == 2


@pytest.mark.parametrize("fault", ["duplicate", "error", "limit", "bill", "truncated"])
def test_no_retry_or_raw_output(tmp_path, monkeypatch, fault):
    def mock(endpoint, body, secret):
        if fault == "error":
            raise TimeoutError(secret)
        r = reply('{"answer":"未知"}')
        if fault == "limit":
            r["usage"]["completion_tokens"] = 999999
        if fault == "bill":
            del r["usage"]
        if fault == "duplicate":
            r["choices"][0]["message"]["content"] = '{"answer":"未知","answer":"未知"}'
        if fault == "truncated":
            r["choices"][0]["finish_reason"] = "length"
        return r
    monkeypatch.setattr(p, "post", mock)
    report = p.run(**config(tmp_path/"r"))
    assert not report["complete"] and report["attempted"] == 1 and "metrics" not in report
    assert not report["usageKnown"]
    assert all("fixture-test-only" not in f.read_text(encoding="utf8") for f in tmp_path.rglob("*.json"))


def test_require_exact_send_switch(tmp_path, monkeypatch):
    args = config(tmp_path / "r")
    args["send"] = "false"
    with pytest.raises(ValueError):
        p.run(**args)
    import sys
    monkeypatch.setattr(sys, "argv", ["gpt_probe.py", "--s", "--model", "test-model",
                        "--base", args["base"], "--cap", "2", "--out", str(args["out"])])
    with pytest.raises(SystemExit) as e:
        p.main()
    assert e.value.code == 2 and not args["out"].exists()


@pytest.mark.parametrize("model", ["other-model", "", None, "fixture-test-only"])
def test_stop_on_model_drift_or_unusable_id(tmp_path, monkeypatch, model):
    responses = [reply('{"answer":"未知"}'), reply('{"answer":"未知"}')]
    responses[1]["model"] = model
    monkeypatch.setattr(p, "post", lambda *args: responses.pop(0))
    report = p.run(**config(tmp_path / "r"))
    assert not report["complete"] and report["attempted"] == 2 and "metrics" not in report
    assert all("fixture-test-only" not in f.read_text(encoding="utf8") for f in tmp_path.rglob("*.json"))


def test_full_offline_comparison_against_corrected_counts(tmp_path, monkeypatch):
    args = config(tmp_path / "full")
    args.update(cap=48, pairs=24)
    monkeypatch.setattr(p, "post", lambda *args: reply('{"answer":"未知"}'))
    report = p.run(**args)
    assert report["complete"] and report["attempted"] == 48
    assert report["metrics"]["pending"] == 48
    delta = report["deltaPercentagePoints"]
    assert delta["qwen3:4b"] == dict(accuracy=-37.5, recall=-37.5,
                                    falsePositiveRate=-37.5, pairAccuracy=-4.17)
    assert delta["qwen3:1.7b"]["accuracy"] == -52.08
    assert delta["qwen3:1.7b"]["recall"] == -41.67


def test_luna_small_completion_budget_and_stable_probe_prefix():
    jobs = p.prepare(24)
    prefix = [p.payload(x, "gpt-6-luna", 128) for x in p.prepare(1)]
    assert prefix == [p.payload(x, "gpt-6-luna", 128) for x in jobs[:2]]
    for job, body in zip(jobs[:2], prefix, strict=True):
        data = json.loads(body)
        assert data["messages"] == job["messages"]
        assert data["reasoning_effort"] == "none" and data["max_completion_tokens"] == 128
        assert data["prompt_cache_options"] == {"mode": "explicit"}
        assert data["response_format"]["json_schema"]["strict"] is True


def test_official_tls_tunnel_only(monkeypatch):
    from unittest.mock import Mock
    from types import SimpleNamespace
    connector = Mock()
    monkeypatch.setattr(p, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(p, "HTTPSConnection", connector)
    monkeypatch.setattr(p, "proxy_bypass", lambda host: False)
    monkeypatch.setattr(p, "getproxies", lambda: {"https": "http://127.0.0.1:9999"})
    conn = p.connection("api.openai.com", 443)
    connector.assert_called_once_with("127.0.0.1", 9999, timeout=45)
    conn.set_tunnel.assert_called_once_with("api.openai.com", 443)
    connector.reset_mock()
    p.connection("example.invalid", 443)
    connector.assert_called_once_with("example.invalid", 443, timeout=45)
    conn.set_tunnel.assert_not_called()
    connector.reset_mock()
    monkeypatch.setattr(p, "proxy_bypass", lambda host: True)
    p.connection("api.openai.com", 443)
    connector.assert_called_once_with("api.openai.com", 443, timeout=45)
    conn.set_tunnel.assert_not_called()


def test_default_luna_receipts_exclude_server_text(tmp_path, monkeypatch):
    def mock(endpoint, body, secret):
        item = reply('{"answer":"未知"}')
        item.update(model="gpt-6-luna", service_tier="default", extra=secret)
        item["usage"].update(total_tokens=26,
                            prompt_tokens_details=dict(cached_tokens=0, cache_write_tokens=0),
                            completion_tokens_details=dict(reasoning_tokens=0))
        return item
    monkeypatch.setattr(p, "post", mock)
    args = config(tmp_path / "study")
    args.update(base="https://api.openai.com/v1", model="gpt-6-luna")
    result = p.run(**args)
    assert result["newAttempts"] == 2 and result["complete"]
    data = json.loads((args["out"] / "timing.json").read_bytes())
    lines = (args["out"] / "usage.jsonl").read_bytes().splitlines()
    assert [json.loads(row) for row in lines] == data
    assert len(data) == 2 and [x["case"] for x in data] == list(result["responses"])
    assert all(x["total_tokens"] == 26 and x["tier"] == "default" for x in data)
    assert all(b"fixture-test-only" not in path.read_bytes() for path in args["out"].iterdir())


def test_unknown_charges_are_not_silently_zero():
    data = p.usage_receipt(dict(usage={}), b"{}", {"case": "g01a"}, 1, 2)
    assert data["tier"] is None and data["cached_tokens"] is None
    assert data["cache_write_tokens"] is None and data["reasoning_tokens"] is None
