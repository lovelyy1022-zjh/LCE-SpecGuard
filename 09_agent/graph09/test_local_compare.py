"""Mock-only contract tests, without network, model usage or file writes."""
from copy import deepcopy
import json
from pathlib import Path
import socket

import pytest

import local_compare as local


def response(model, content):
    return dict(model=model, message=dict(content=content), done=True,
                done_reason="stop", prompt_eval_count=13, eval_count=7)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def block(*args, **kwargs):
        pytest.fail("unexpected network access")
    monkeypatch.setattr(socket.socket, "connect", block)
    monkeypatch.setattr(socket, "getaddrinfo", block)


@pytest.mark.parametrize("suite", local.SUITES)
@pytest.mark.parametrize("tag", local.PREFIX)
def test_order_protocol_failures_and_separate_scoring(suite, tag, monkeypatch):
    module, pairs = local.SUITES[suite]
    jobs = module.prepare(pairs)
    checked, requests, saved, mkdir = [], [], [], []
    texts = {}

    def check(model):
        checked.append(model)
        return local.MODELS[model]

    def api(action, payload=None):
        if action == "version":
            return {"version": "test"}
        assert action == "chat"
        job = jobs[len(requests)]
        requests.append(deepcopy(payload))
        if len(requests) == 1:
            texts[job["case"]] = None
            raise TimeoutError
        if len(requests) == 2:
            texts[job["case"]] = None
            return response(tag, '{"answer":null}')
        answer = job["format"]["properties"]["answer"]["enum"][0]
        raw = json.dumps(dict(answer=answer))
        texts[job["case"]] = raw
        return response(tag, raw)

    monkeypatch.setattr(local, "check", check)
    monkeypatch.setattr(local, "api", api)
    monkeypatch.setattr(Path, "mkdir", lambda path, **kw: mkdir.append((path.name, kw)))
    monkeypatch.setattr(local, "save", lambda path, data: saved.append(deepcopy(data)))
    report = local.run(suite, tag)
    assert checked == [tag, tag]
    assert mkdir == [(local.PREFIX[tag] + "-" + suite, dict(parents=True, exist_ok=False))]
    assert len(requests) == 2*pairs == report["attempted"] == len(report["responses"])
    assert not any(s["complete"] or "metrics" in s for s in saved[:-1])
    assert saved[-1]["complete"] and report["metrics"] == module.score(texts)
    assert report["metrics"]["invalid"] == 2
    assert report["questionsSHA256"] == local.fingerprint(jobs)
    assert list(report["responses"]) == [job["case"] for job in jobs]
    for job, req in zip(jobs, requests, strict=True):
        assert req == dict(model=tag, messages=job["messages"], format=job["format"],
                           options=dict(temperature=0, seed=42, num_ctx=2048, num_predict=100),
                           think=False, stream=False, keep_alive="5m")
        assert report["responses"][job["case"]]["questionSHA256"] == local.fingerprint(job)


@pytest.mark.parametrize("content", ['{"answer":"A","answer":"A"}', '{"answer":"A","extra":1}',
                                      '{"answer":"wrong"}', '[]', 'null', 'text {"answer":"A"}', None])
def test_invalid_answers(content):
    job = local.missing_probe.prepare(1)[0]
    row = local.parse(response("model", content), "model", job)
    assert row["answer"] is None and row["issue"] == "invalid-answer"
    assert row["prompt_tokens"] == 13 and row["completion_tokens"] == 7


def test_wrong_identity_and_truncation():
    job = local.missing_probe.prepare(1)[0]
    reply = response("model", '{"answer":"A"}')
    assert local.parse(reply, "another", job)["answer"] is None
    reply.update(done_reason="length")
    assert local.parse(reply, "model", job)["answer"] is None
