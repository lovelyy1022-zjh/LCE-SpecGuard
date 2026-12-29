"""Two-by-two order audit, with explicit per-call cost limits and reusable receipts."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"staged09"))
from paired_gpt import archive, variants, decode, one, sol, check, sha, digest, obj, save
from exclusive_vote import chain

COMPARISONS = (("base", "rows"), ("base", "labels"), ("base", "both"),
               ("rows", "both"), ("labels", "both"))


def experiment(raw):
    base, both = variants(raw)
    tests = {"base": base, "both": both}
    for name, row, option in [("rows", both, base), ("labels", base, both)]:
        wire = json.loads(row[0])
        content = json.loads(wire["messages"][1]["content"])
        source = json.loads(json.loads(option[0])["messages"][1]["content"])
        content["codes"] = source["codes"]
        wire["messages"][1]["content"] = chain.dump(content)
        payload = sol.body(dict(messages=wire["messages"], format=wire["response_format"]["json_schema"]["schema"]))
        check(len(payload) < 50000, "projection too long")
        tests[name] = payload, row[1], option[2]
    return tests


def tally(records, answers):
    stats = {}
    for first, second in COMPARISONS:
        c = Counter(dict(planned=0, observed=0, valid=0, comparable=0, stable=0, unanimous=0))
        for pairs in records.values():
            a, b = [pairs[k] for k in (first, second)]
            if a[0] == b[0]:
                continue
            c["planned"] += 1
            if not all(sha(t[0]) in answers for t in (a, b)):
                continue
            c["observed"] += 1
            x, y = [decode(answers[sha(raw)]["answer"], order, codes) for raw, order, codes in (a, b)]
            if not x or not y:
                continue
            check(set(x) == set(y), "unpaired component")
            c.update(valid=1, comparable=len(x), stable=sum(v == y[r] for r, v in x.items()),
                     unanimous=x == y)
        stats[first+"-"+second] = dict(c)
    return stats


def run(history, previous, folder, cap=0):
    inputs = {key: experiment(r["raw"]) for key, r in sorted(archive(history).items())}
    requests = {}
    for axis in ("base", "both", "rows", "labels"):
        for t in inputs.values():
            v = t[axis][0]
            requests[sha(v)] = v
    old = {sha(t[k][0]) for t in inputs.values() for k in ("base", "both")}
    spec = dict(implementation=digest(Path(__file__)), count=len(requests), model=sol.MODEL,
                orders={k: {a: sha(item[0]) for a, item in tests.items()} for k, tests in inputs.items()})
    check(0 <= cap <= len(requests) <= 144, "bad cap")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder/"contract.json"
    if not path.exists():
        save(path, spec)
    check(obj(path) == spec, "changed experiment")
    existing = obj(previous/"contract.json")
    check(existing["pairs"] == {k: [r["base"], r["both"]] for k, r in spec["orders"].items()},
          "unexpected original order contract")
    primary, extra = previous/"paired-receipts", folder/"extra-receipts"
    answers = {}
    for location, allowed in [(primary, old), (extra, requests.keys() - old)]:
        started = {f.stem for f in location.glob("*.started")}
        check(started == {f.stem for f in location.glob("*.json")} <= allowed, "reconcile prior calls")
        for k in sorted(started):
            check((location/(k+".started")).read_text("ascii") == k, "marker drift")
            answers[k] = one(location/(k+".json"), requests[k], False)
    pending = [k for k in requests if k not in answers]
    check(cap <= len(pending), "cap exceeds pending")
    for k in pending[:cap]:
        location = primary if k in old else extra
        answers[k] = one(location/(k+".json"), requests[k], True)
        print("verified", len(answers), sol.cost([r["usage"] for r in answers.values()]), flush=True)
    result = dict(model=sol.MODEL, effort=sol.EFFORT, cases=len(inputs), requests=len(requests),
                  devices=sum(len(x["base"][1]) for x in inputs.values()), contract=digest(path),
                  snapshots=sorted({a["snapshot"] for a in answers.values()}),
                  usage=sol.cost([a["usage"] for a in answers.values()]), order=tally(inputs, answers))
    p = folder/("status-%03d.json" % len(answers))
    if not p.exists():
        save(p, result)
    check(obj(p) == result, "receipt mismatch")
    print(result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(allow_abbrev=False)
    for name in ("history", "previous", "folder"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--cap", type=int, default=0, help="number of additional paid calls")
    run(**vars(parser.parse_args()))
