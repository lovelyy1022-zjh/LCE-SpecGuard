"""Explicit, bounded comparison on graph09 synthetic data only (no editor or project input)."""
import argparse
from hashlib import sha256
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from gpt_compare import prepare, score, _unique, corrected_baselines, differences


def target(base):
    url = urlsplit(base)
    if (url.scheme != "https" or not url.hostname or url.username is not None
            or url.password is not None or url.query or url.fragment
            or not re.fullmatch(r"[A-Za-z0-9.-]+(:[0-9]+)?", url.netloc)
            or not re.fullmatch(r"(?:/[A-Za-z0-9_-]+)*/?", url.path)
            or any(c.isspace() for c in base)):
        raise ValueError("expected an HTTPS API base without credentials, query or fragment")
    return url.hostname, url.port or 443, url.path.rstrip("/") + "/chat/completions"


def payload(job, model, limit):
    if not re.fullmatch(r"[A-Za-z0-9._/-]{1,96}", model):
        raise ValueError("model name required")
    if type(limit) is not int or not 16 <= limit <= 1024:
        raise ValueError("completion limit must be 16..1024")
    # Keep each conversation independent. Never send local keys, replies or ground truth.
    data = dict(model=model, messages=job["messages"], max_completion_tokens=limit,
                stream=False, response_format=dict(type="json_schema",
                json_schema=dict(name="circuit_state", strict=True, schema=job["format"])))
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()


def post(endpoint, body, secret):
    host, port, path = endpoint
    conn = HTTPSConnection(host, port, timeout=45)
    try:
        conn.request("POST", path, body, {"Content-Type": "application/json",
                                         "Authorization": "Bearer " + secret})
        reply = conn.getresponse()
        if reply.status != 200:  # Never follow redirects, retry or include server text.
            raise ValueError("HTTP request rejected")
        raw = reply.read(65537)
        if len(raw) > 65536:
            raise ValueError("oversized reply")
        return json.loads(raw, object_pairs_hook=_unique)
    finally:
        conn.close()


def parse(reply, job, limit):
    choices = reply["choices"]
    if not isinstance(choices, list) or len(choices) != 1 or choices[0].get("finish_reason") != "stop":
        raise ValueError("incomplete reply")
    msg = choices[0]["message"]
    if msg.get("refusal") or msg.get("tool_calls"):
        raise ValueError("no final answer")
    obj = json.loads(msg["content"], object_pairs_hook=_unique)
    if (not isinstance(obj, dict) or set(obj) != {"answer"}
            or obj["answer"] not in job["format"]["properties"]["answer"]["enum"]):
        raise ValueError("invalid answer")
    used = reply["usage"]
    bill = {k: used[k] for k in ("prompt_tokens", "completion_tokens")}
    if any(type(n) is not int or n < 0 for n in bill.values()) or bill["completion_tokens"] > limit:
        raise ValueError("invalid token usage")
    return obj, bill


def run(*, pairs=1, model="unconfigured", limit=128, send=False, base=None, cap=None, out=None):
    if type(send) is not bool:
        raise ValueError("send must be an explicit boolean")
    jobs = prepare(pairs)
    baselines = corrected_baselines() if pairs == 24 else None
    requests = [payload(job, model, limit) for job in jobs]
    result = dict(mode="offline-plan", model=model, pairs=pairs, requests=len(jobs),
                  attempted=0, maxCompletionTokens=len(jobs)*limit,
                  payloadBytes=sum(map(len, requests)),
                  planSHA256=sha256(b"\n".join(requests)).hexdigest())
    if not send:
        return result
    if (not base or not out or model == "unconfigured" or type(cap) is not int
            or not len(jobs) <= cap <= 48):
        raise ValueError("send requires a model, base URL, fresh output and sufficient request cap")
    endpoint = target(base)
    secret = os.environ.get("LCE_GPT_API_KEY", "")
    if not secret or secret in model or secret in base or not secret.isascii() or any(ord(c) < 33 or ord(c) > 126 for c in secret):
        raise ValueError("set LCE_GPT_API_KEY locally")
    result.update(mode="external", complete=False, usageKnown=True, promptTokens=0,
                  completionTokens=0, responses={}, provider=endpoint[0])
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    # A partial run must not silently become a complete comparison or re-spend the budget.
    (out / "plan.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    answers = {j["case"]: None for j in jobs}
    for job, body in zip(jobs, requests, strict=True):
        result["attempted"] += 1
        try:
            reply = post(endpoint, body, secret)
            answer, bill = parse(reply, job, limit)
            # Model aliases may resolve to a dated snapshot. Reject mixing snapshots.
            actual = reply.get("model")
            if (not isinstance(actual, str) or not re.fullmatch(r"[A-Za-z0-9._/:-]{1,128}", actual)
                    or secret in actual or result.get("reportedModel", actual) != actual):
                raise ValueError("missing or inconsistent returned model")
            result["reportedModel"] = actual
        except (Exception, KeyboardInterrupt):
            result.update(usageKnown=False, stoppedAt=job["case"],
                          failure="response, usage or transport failure; no retry")
            break
        answers[job["case"]] = json.dumps(answer, ensure_ascii=False)
        result["responses"][job["case"]] = dict(**answer, **bill)
        result["promptTokens"] += bill["prompt_tokens"]
        result["completionTokens"] += bill["completion_tokens"]
        (out / (job["case"]+".json")).write_text(
            json.dumps(result["responses"][job["case"]], ensure_ascii=False), encoding="utf8")
    else:
        result.update(complete=True, metrics=score(answers))
        if baselines is not None:
            result["deltaPercentagePoints"] = differences(result["metrics"], baselines)
    (out / "report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--pairs", type=int, default=1)
    parser.add_argument("--model", default="unconfigured")
    parser.add_argument("--limit", type=int, default=128)
    parser.add_argument("--send", action="store_true")
    parser.add_argument("--base")
    parser.add_argument("--cap", type=int)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        result = run(**vars(args))
    except (ValueError, OSError):
        parser.error("check model, limit, pairs, HTTPS base, request cap, local key and fresh output")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 2 if result.get("complete") is False else 0


if __name__ == "__main__":
    raise SystemExit(main())
