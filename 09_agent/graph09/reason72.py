"""One fixed 72-question reasoning run. No automatic retry, no local design input."""
import argparse
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from time import perf_counter

import compare72 as old
import gpt_probe as api

MODEL = "gpt-6.2-sol"
EFFORT = "medium"
LIMIT = 3072
ENDPOINT = ("api.openai.com", 443, "/v1/chat/completions")
PREVIOUS = "3401b2cf11c04e6d94a19feb99d462495ebd80754d77e2a589633c0c4b43e4e7"
RATES = dict(input="2", output="10", cached="0.10", write30m="2.50")
require = old.require


def baseline():
    content = old.DATA.read_bytes().replace(b"\r\n", b"\n")
    require(sha256(content).hexdigest() == PREVIOUS, "changed reference run")
    return json.loads(content, object_pairs_hook=api._unique)


def questions():
    previous = baseline()
    result = []
    for suite, (provider, count) in old.SUITES.items():
        jobs = provider.prepare(count)
        group = previous["suites"][suite]
        require(group["order"] == [x["case"] for x in jobs] and
                group["questionsSHA256"] == old.local.fingerprint(jobs), "question drift")
        result.extend((suite, job) for job in jobs)
    require(len({job["case"] for _, job in result}) == len(result) == 72, "invalid cases")
    return result


def body(job):
    obj = dict(model=MODEL, messages=job["messages"], stream=False, reasoning_effort=EFFORT,
               max_completion_tokens=LIMIT, prompt_cache_options={"mode": "explicit"},
               response_format=dict(type="json_schema", json_schema=dict(
                   name="circuit_state", strict=True, schema=job["format"])))
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()


def usage(reply):
    u = reply["usage"]
    result = dict(prompt=u["prompt_tokens"], completion=u["completion_tokens"],
                  reasoning=u["completion_tokens_details"]["reasoning_tokens"],
                  cached=u["prompt_tokens_details"]["cached_tokens"],
                  write=u["prompt_tokens_details"]["cache_write_tokens"])
    require(all(type(x) is int and x >= 0 for x in result.values()) and
            u["total_tokens"] == result["prompt"] + result["completion"], "invalid usage")
    return result


def cost(rows):
    fields = ("prompt", "completion", "reasoning", "cached", "write")
    sums = {k: 0 for k in fields}
    for row in rows:
        require(all(type(row[k]) is int and row[k] >= 0 for k in fields)
                and 0 < row["prompt"] <= 272000 and row["reasoning"] <= row["completion"] <= LIMIT
                and row["cached"] + row["write"] <= row["prompt"], "unverified billing counters")
        for k in fields:
            sums[k] += row[k]
    # Reasoning tokens are already in completion. Never add them again.
    plain = sums["prompt"] - sums["cached"] - sums["write"]
    usd = (plain * Decimal(RATES["input"]) + sums["completion"] * Decimal(RATES["output"])
           + sums["cached"] * Decimal(RATES["cached"]) + sums["write"] * Decimal(RATES["write30m"])) / 1_000_000
    return dict(calls=len(rows), **sums, usd=format(usd, ".8f"))


def extract(reply, job):
    model = reply["model"]
    require(isinstance(model, str) and re.fullmatch(re.escape(MODEL) + r"(?:-\d{4}-\d\d-\d\d)?", model),
            "unexpected model")
    require(reply.get("service_tier") in ("default", "standard"), "unexpected service tier")
    tokens = usage(reply)
    cost([tokens])
    try:
        value, _ = api.parse(reply, job, LIMIT)
        answer, state = value["answer"], "ok"
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, RecursionError):
        answer, state = None, "invalid"
    return dict(model=model, tier=reply["service_tier"], usage=tokens, answer=answer, state=state)


def send_once(payload, key):
    host, port, path = ENDPOINT
    conn = api.connection(host, port)
    conn.timeout = 100
    try:
        conn.request("POST", path, payload, {"Content-Type": "application/json",
                                             "Authorization": "Bearer " + key})
        response = conn.getresponse()
        raw = response.read(262145)
        if response.status != 200:
            error = {}
            try:
                info = json.loads(raw)["error"]
                for name in ("type", "code", "param"):
                    v = info.get(name)
                    if isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9._-]{1,48}", v) and key not in v:
                        error[name] = v
            except (ValueError, KeyError, AttributeError, TypeError):
                pass
            print("HTTP", response.status, error, flush=True)
            raise ValueError("request rejected")
        require(len(raw) <= 262144, "reply too large")
        return json.loads(raw, object_pairs_hook=api._unique)
    finally:
        conn.close()


def check_receipt(row, suite, job, index):
    require(row["index"] == index and row["suite"] == suite and row["case"] == job["case"]
            and row["payloadSHA256"] == sha256(body(job)).hexdigest()
            and row["tier"] in ("default", "standard") and row["effort"] == EFFORT
            and re.fullmatch(re.escape(MODEL) + r"(?:-\d{4}-\d\d-\d\d)?", row["model"]),
            "receipt does not match request")
    choices = job["format"]["properties"]["answer"]["enum"]
    require((row["state"] == "ok" and row["answer"] in choices)
            or (row["state"] == "invalid" and row["answer"] is None), "invalid recorded answer")
    cost([row["usage"]])


def read_run(folder, jobs):
    rows = []
    for i, (suite, job) in enumerate(jobs, 1):
        path = folder / f"{i:02d}.json"
        if not path.exists():
            require(not (folder / f"{i:02d}.started").exists(), "unresolved call, no retry")
            continue
        require(i == len(rows)+1, "gap in saved receipts")
        row = old.read(path)
        check_receipt(row, suite, job, i)
        require(not rows or row["model"] == rows[0]["model"], "mixed snapshots")
        rows.append(row)
    return rows


def run(folder=None, *, send=False, cap=0):
    require(type(send) is bool and type(cap) is int, "bad controls")
    jobs = questions()
    rows = read_run(folder, jobs) if folder else []
    plan = dict(model=MODEL, effort=EFFORT, limit=LIMIT, done=len(rows), remaining=72-len(rows),
                requestSHA256=sha256(b"\n".join(body(j) for _, j in jobs)).hexdigest())
    if not send:
        return plan
    require(folder and 1 <= cap <= plan["remaining"], "invalid additional request count")
    key = os.environ.get("LCE_GPT_API_KEY", "")
    require(re.fullmatch(r"[!-~]{8,4096}", key), "missing process credential")
    folder.mkdir(exist_ok=True, parents=True)
    start = len(rows)
    for i in range(start+1, start+cap+1):
        suite, job = jobs[i-1]
        payload = body(job)
        signature = sha256(payload).hexdigest()
        # Exclusive reservation survives process interruption. Never infer that a pending call is free.
        with (folder / f"{i:02d}.started").open("x", encoding="ascii") as f:
            f.write(signature)
        tick = perf_counter()
        try:
            item = extract(send_once(payload, key), job)
        except Exception as exc:
            raise RuntimeError(f"stopped at request {i} ({type(exc).__name__}), inspect before continuing") from None
        item.update(index=i, suite=suite, case=job["case"], effort=EFFORT, payloadSHA256=signature,
                    seconds=round(perf_counter()-tick, 3))
        with (folder / f"{i:02d}.json").open("x", encoding="utf8") as f:
            json.dump(item, f, ensure_ascii=False)
        check_receipt(item, suite, job, i)
        require(not rows or item["model"] == rows[0]["model"], "changed model")
        rows.append(item)
        if i % 6 == 0 or i == start+1:
            print(i, item["state"], cost([r["usage"] for r in rows]), flush=True)
        if i > 1 and all(x["state"] != "ok" for x in rows[-2:]):
            raise RuntimeError("consecutive invalid outputs")
    return dict(done=len(rows), newCalls=cap, complete=len(rows)==72, bill=cost([r["usage"] for r in rows]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--folder", type=Path)
    parser.add_argument("--send", action="store_true")
    parser.add_argument("--cap", type=int, default=0)
    print(run(**vars(parser.parse_args())))
