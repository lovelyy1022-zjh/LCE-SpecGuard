"""Replay and seal validation precede opening the key. Grade the actual final reply only."""
from pathlib import Path
import sys

from run_steps import validate, HERE, sha, manifest, canonical, read, require, targets, save, legacy
from staged import Replay, proto
from agent import render


def grade(label, run):
    tools = [t for t in run["tools"] if t["net"] == label["net"]]
    require(len(tools) <= 1, "duplicate target")
    t = tools[0] if tools else {}
    a = t.get("final", {})
    pin = a.get("at") in label["allowed"]
    count = a.get("count") == label["count"] if "count" in a else None
    verdict = a.get("verdict") == label["verdict"]
    correct = pin and verdict and (label["task"] == "power" or count is True)
    hits = [f for f in run["findings"] if f["confirmed"] and f["net"] == label["net"]]
    require(len(hits) <= 1, "duplicate finding")
    detected = bool(hits and correct and label["verdict"] in legacy.CATEGORIES and
                    hits[0]["category"] == legacy.CATEGORIES[label["verdict"]] and
                    hits[0]["evidence"] == a["at"])
    return dict(pin=pin, count=count, verdict=verdict, correct=correct, confirmed=bool(hits),
                detected=detected, pending=any(p["net"] == label["net"] for p in run["pending"]))


def verify(store, stamp):
    require(sha(store/"seal.json") == stamp, "wrong seal")
    seal = read(store/"seal.json")
    lock = validate(seal["freeze"], store)
    dest = store/"measured"
    require(manifest(dest) == seal["files"], "archive drift")
    blocked = set(read(store/"prior.json"))
    records, timings = {}, {}
    for name, info in lock["boards"].items():
        raw = (HERE/"boards"/(name+".json")).read_bytes()
        records[name], timings[name] = {}, {}
        for arm in info["order"]:
            folder = dest/name/arm
            client = Replay(folder)
            wire = list(client.records)
            run = targets(raw, client, arm)
            require(not client.invalid and not client.records, "unmatched wire")
            proto.guard(run, read(folder/"review.json"))
            require(render(run).encode() == (folder/"report.md").read_bytes(), "report drift")
            require(not run["executed"] and not run["executable"] and not run["proposals"], "write")
            require(len(run["requests"]) == len(wire) <= lock["budget"][arm], "budget")
            for entry in wire:
                fp = canonical(entry["request"])
                require(fp not in blocked, "repeated request")
                blocked.add(fp)
            records[name][arm] = run
            timings[name][arm] = dict(seconds=round(sum(x["seconds"] for x in wire),3),
                calls=len(wire), failures=len(run["failures"]), finalized=run["finalized"])
    return lock, seal, records, timings


def evaluate(store, stamp):
    lock, seal, records, timings = verify(store, stamp)
    require(sha(HERE/"key.json") == lock["key"], "wrong key")
    keys = read(HERE/"key.json")
    require(keys.keys() == records.keys(), "incomplete board set")
    result = dict(freeze=seal["freeze"], seal=stamp, seconds=round(seal["seconds"],2),
                  ready=False, executed=False, boards={})
    for name, labels in keys.items():
        items = []
        for i, label in enumerate(labels):
            row = dict(index=i, task=label["task"], defect=label["verdict"] in legacy.CATEGORIES)
            for arm in ("old","new"):
                row[arm] = grade(label, records[name][arm])
            items.append(row)
        result["boards"][name] = dict(items=items, timings=timings[name])
    save(store/"paired.json", result)
    return result


if __name__ == "__main__":
    print("verified", len(evaluate(Path(sys.argv[1]), sys.argv[2])["boards"]))
