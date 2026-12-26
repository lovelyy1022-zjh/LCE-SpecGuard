"""Explicit, bounded comparison on synthetic circuits only (no editor or project input)."""
import argparse
from hashlib import sha256
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
from time import perf_counter
from urllib.parse import urlsplit
from urllib.request import getproxies, proxy_bypass

from gpt_compare import prepare, score, _unique, corrected_baselines, differences


def target(base):
    url = urlsplit(base)
    if (url.scheme != "https" or not url.hostname or url.username is not None
            or url.password is not None or url.query or url.fragment
            or not re.fullmatch(r"[A-Za-z0-9.-]+(:[0-9]+)?", url.netloc)
            or not re.fullmatch(r"(?:/[A-Za-z0-9._~-]+)*/?", url.path)
            or any(part in (".", "..") for part in url.path.split("/"))
            or url.port == 0 or url.path.rstrip("/").lower().endswith("/chat/completions")
            or any(c.isspace() for c in base)):
        raise ValueError("expected an HTTPS API base without credentials, query or fragment")
    return url.hostname, url.port or 443, url.path.rstrip("/") + "/chat/completions"


def payload(job, model, limit):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/:-]{0,95}", model):
        raise ValueError("model name required")
    if type(limit) is not int or not 16 <= limit <= 1024:
        raise ValueError("completion limit must be 16..1024")
    # Keep each conversation independent. Never send local keys, replies or ground truth.
    data = dict(model=model, messages=job["messages"], max_completion_tokens=limit,
                stream=False, response_format=dict(type="json_schema",
                json_schema=dict(name="circuit_state", strict=True, schema=job["format"])))
    if model == "gpt-6-luna":
        # Same preset as the project's official OpenAI benchmark. Include in the plan hash.
        data.update(reasoning_effort="none", prompt_cache_options={"mode": "explicit"})
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()


def connection(host, port):
    # Honor a Windows loopback CONNECT proxy on the official endpoint only.
    # HTTPSConnection verifies the destination certificate before sending headers.
    if os.name == "nt" and (host, port) == ("api.openai.com", 443):
        proxy = urlsplit(getproxies().get("https", ""))
        if (proxy.scheme == "http" and proxy.hostname in ("127.0.0.1", "::1")
                and proxy.port and proxy.username is None and not proxy_bypass(host)):
            conn = HTTPSConnection(proxy.hostname, proxy.port, timeout=45)
            conn.set_tunnel(host, port)
            return conn
    return HTTPSConnection(host, port, timeout=45)


def post(endpoint, body, secret):
    host, port, path = endpoint
    conn = connection(host, port)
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


def usage_receipt(reply, body, job, order, elapsed):
    """Normalized successful response metadata. Never log headers or arbitrary text."""
    usage = reply["usage"]
    tier = reply.get("service_tier")
    result = dict(order=order, case=job["case"], payloadSHA256=sha256(body).hexdigest(),
                  httpStatus=200, finishReason="stop", seconds=round(elapsed, 3),
                  tier=tier if tier in ("default", "standard", "priority", "flex", "fast") else None)
    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
        value = usage.get(key)
        result[key] = value if type(value) is int and value >= 0 else None
    for group, keys in (("prompt_tokens_details", ("cached_tokens", "cache_write_tokens")),
                        ("completion_tokens_details", ("reasoning_tokens",))):
        detail = usage.get(group)
        for key in keys:
            value = detail.get(key) if isinstance(detail, dict) else None
            result[key] = value if type(value) is int and value >= 0 else None
    return result


def model_name(value, secret):
    return (isinstance(value, str) and (not secret or secret not in value)
            and re.fullmatch(r"[A-Za-z0-9._/:-]{1,128}", value) is not None)


def _read_json(path):
    with path.open("rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError("oversized local record")
    return json.loads(raw, object_pairs_hook=_unique)


def _reuse_probe(folder, endpoint_id, model, limit, jobs, bodies, secret):
    """Check a successful, identical two-question prefix before opening a socket."""
    path = Path(folder)
    plan = _read_json(path / "plan.json")
    report = _read_json(path / "report.json")
    signature = dict(mode="external", suite="graph", model=model, pairs=1, requests=2,
                     maxCompletionTokens=2*limit, endpointSHA256=endpoint_id,
                     planSHA256=sha256(b"\n".join(bodies[:2])).hexdigest())
    if any(not isinstance(r, dict) or any(r.get(k) != v for k, v in signature.items())
           for r in (plan, report)):
        raise ValueError("probe plan mismatch")
    actual = report.get("reportedModel")
    if (report.get("complete") is not True or report.get("usageKnown") is not True
            or report.get("attempted") != 2 or report.get("newAttempts") != 2
            or report.get("reusedRequests") != 0 or not model_name(actual, secret)):
        raise ValueError("unconfirmed probe")
    rows, answers = {}, {}
    for job in jobs[:2]:
        key = job["case"]
        row = _read_json(path / (key + ".json"))
        if (not isinstance(row, dict) or set(row) != {"answer", "prompt_tokens", "completion_tokens"}
                or row["answer"] not in job["format"]["properties"]["answer"]["enum"]
                or any(type(row[k]) is not int or row[k] < 0 for k in ("prompt_tokens", "completion_tokens"))
                or row["completion_tokens"] > limit):
            raise ValueError("bad probe answer")
        rows[key] = row
        answers[key] = json.dumps({"answer": row["answer"]}, ensure_ascii=False)
    if (report.get("responses") != rows or report.get("metrics") != score(answers)
            or report.get("promptTokens") != sum(r["prompt_tokens"] for r in rows.values())
            or report.get("completionTokens") != sum(r["completion_tokens"] for r in rows.values())):
        raise ValueError("probe record mismatch")
    return actual, rows, answers


def run(*, pairs=1, model="unconfigured", limit=128, send=False, base=None, cap=None, out=None,
        reuse_probe=None, suite="graph"):
    if type(send) is not bool or suite not in ("graph", "missing"):
        raise ValueError("check send and suite")
    if suite == "missing":
        if reuse_probe is not None:
            raise ValueError("only graph09 supports a reusable probe")
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "witness09"))
        try:
            import missing_probe
        finally:
            sys.path.pop(0)
        jobs = missing_probe.prepare(pairs)
        scorer = missing_probe.score
    else:
        jobs, scorer = prepare(pairs), score
    baselines = corrected_baselines() if suite == "graph" and pairs == 24 else None
    requests = [payload(job, model, limit) for job in jobs]
    reused = 2 if reuse_probe is not None else 0
    if reused and (pairs != 24 or not base or model == "unconfigured"):
        raise ValueError("supply the full graph09 plan with the original model and URL")
    endpoint = target(base) if base else None
    endpoint_id = sha256(json.dumps(endpoint).encode()).hexdigest() if endpoint else None
    result = dict(mode="offline-plan", suite=suite, model=model, pairs=pairs, requests=len(jobs),
                  attempted=0, newAttempts=0, reusedRequests=reused,
                  plannedNewRequests=len(jobs)-reused, maxCompletionTokens=len(jobs)*limit,
                  maxNewCompletionTokens=(len(jobs)-reused)*limit, payloadBytes=sum(map(len, requests)),
                  planSHA256=sha256(b"\n".join(requests)).hexdigest(), endpointSHA256=endpoint_id)
    secret = ""
    if send:
        if (not base or not out or model == "unconfigured" or type(cap) is not int
                or not len(jobs)-reused <= cap <= 48):
            raise ValueError("send requires a model, base URL, fresh output and sufficient request cap")
        secret = os.environ.get("LCE_GPT_API_KEY", "")
        if (not secret or secret in model or secret in base or not secret.isascii()
                or any(ord(c) < 33 or ord(c) > 126 for c in secret)):
            raise ValueError("set LCE_GPT_API_KEY locally")
    answers = {j["case"]: None for j in jobs}
    previous = {}
    if reused:
        actual, previous, decoded = _reuse_probe(reuse_probe, endpoint_id, model, limit, jobs, requests, secret)
        result["reportedModel"] = actual
        answers.update(decoded)
    if not send:
        return result
    result.update(mode="external", complete=False, usageKnown=True, attempted=reused,
                  promptTokens=sum(x["prompt_tokens"] for x in previous.values()),
                  completionTokens=sum(x["completion_tokens"] for x in previous.values()),
                  responses=previous.copy(), provider=endpoint[0])
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    (out / "plan.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    for key, row in previous.items():
        (out / (key+".json")).write_text(json.dumps(row, ensure_ascii=False), encoding="utf8")
    metered = (endpoint == ("api.openai.com", 443, "/v1/chat/completions") and model == "gpt-6-luna")
    receipts = []
    for job, body in zip(jobs[reused:], requests[reused:], strict=True):
        result["attempted"] += 1
        result["newAttempts"] += 1
        try:
            started = perf_counter()
            reply = post(endpoint, body, secret)
            elapsed = perf_counter() - started
            answer, bill = parse(reply, job, limit)
            actual = reply.get("model")
            if not model_name(actual, secret) or result.get("reportedModel", actual) != actual:
                raise ValueError("missing or inconsistent returned model")
            result["reportedModel"] = actual
        except (Exception, KeyboardInterrupt):
            result.update(usageKnown=False, stoppedAt=job["case"],
                          failure="response, usage or transport failure; no retry")
            break
        if metered:
            entry = usage_receipt(reply, body, job, result["newAttempts"], elapsed)
            receipts.append(entry)
            with (out / "usage.jsonl").open("a", encoding="utf8") as log:
                log.write(json.dumps(entry) + "\n")
        answers[job["case"]] = json.dumps(answer, ensure_ascii=False)
        result["responses"][job["case"]] = dict(**answer, **bill)
        result["promptTokens"] += bill["prompt_tokens"]
        result["completionTokens"] += bill["completion_tokens"]
        (out / (job["case"]+".json")).write_text(
            json.dumps(result["responses"][job["case"]], ensure_ascii=False), encoding="utf8")
    else:
        result.update(complete=True, metrics=scorer(answers))
        if baselines is not None:
            result["deltaPercentagePoints"] = differences(result["metrics"], baselines)
    if metered:
        (out / "timing.json").write_text(json.dumps(receipts, indent=2), encoding="utf8")
    (out / "report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--suite", choices=["graph", "missing"], default="graph")
    parser.add_argument("--reuse-probe", type=Path)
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
