"""Post-seal only. Reconstruct each request before opening the key. Publish indicators, no transcripts."""
from collections import Counter
import json
from pathlib import Path
import sys
from trial import HERE, validate, require, sha, manifest, canonical, Catalog, FocusedReview, save
from review_focus import report
from agent import legacy, proto
from run import Replay, read
from score import grade


def reconstruct(path, raw, store):
    recorded = read(path/"review.json")
    client = Replay(path)
    run = FocusedReview(raw, client, Catalog(store)).review()
    require(not client.invalid and not client.records, "unverified transport")
    proto.guard(run, recorded)
    require(report(run).encode() == (path/"report.md").read_bytes(), "report drift")
    return run


def paired(run, key):
    require(run["inputSha256"] == key["sha256"], "wrong key binding")
    # Same object-level projection as score_focus.grade_replay, without touching raw replies.
    ratings = {net: dict(r, second=r["answers"]) if r["triggered"] else r
               for net, r in run["ratings"].items()}
    score = grade(key, dict(run, ratings=ratings))
    items = []
    for index, row in enumerate(score["rows"]):
        label = row["expected"]
        task, net = label["task"], label["net"]
        t, = [t for t in run["tools"] if t["net"] == net]
        rc = t.get("recheck", {})
        if task == "rating":
            changed = label["at"] in run["ratings"][net].get("conflicts", [])
        elif task == "input":
            changed = label["at"] in rc.get("targets", [])
        else:
            changed = bool(rc)
        items.append(dict(index=index, task=task, first=row["first"], final=row["final"],
                          supported=row["supported"], rechecked=changed,
                          defect=label["verdict"] in legacy.CATEGORIES))
    return items, score


def evaluate(archive, seal_hash, dest):
    root = archive/"holdout09/private"
    store = archive/"integrated09/private"
    require(sha(root/"seal.json") == seal_hash, "wrong run seal")
    seal = read(root/"seal.json")
    lock = validate(seal["freeze"], store)
    out = root/"measured"
    require(manifest(out) == seal["files"], "archive drift")
    require(sha(root/"prior.json") == lock["requestIndex"], "request history changed")
    blocked = set(read(root/"prior.json"))
    runs = {}
    for name, meta in lock["boards"].items():
        raw = (HERE/"boards"/(name+".json")).read_bytes()
        path = out/name
        run = reconstruct(path, raw, store)
        require(not run["executed"] and not run["executable"] and
                len(run["requests"]) <= meta["limit"], "budget or write")
        for r in run["requests"]:
            fp = canonical(r["request"])
            require(fp not in blocked, "repeated prompt")
            blocked.add(fp)
        runs[name] = run
    require(sha(HERE/"key.json") == lock["key"], "wrong scoring key")
    keys = read(HERE/"key.json")
    require(keys.keys() == runs.keys(), "incomplete sample")
    result = dict(freeze=seal["freeze"], seal=seal_hash, ready=False, seconds=round(seal["seconds"],2), boards={})
    dest.mkdir(exist_ok=False)
    for name, run in runs.items():
        items, score = paired(run, keys[name])
        save(dest/(name+".json"), score)
        require(len(items) == lock["boards"][name]["count"], "denominator mismatch")
        phases = Counter(row["phase"] for row in run["requests"])
        elapsed = Counter()
        by_label = {row["label"]: row["phase"] for row in run["requests"]}
        for p in (out/name).glob("[0-9][0-9][0-9]_*.json"):
            row = read(p)
            if row["label"] in by_label:
                elapsed[by_label[row["label"]]] += row["seconds"]
        old = score["legacyScore"]
        result["boards"][name] = dict(items=items, phases=dict(phases),
            secondsByPhase={k:round(v,3) for k,v in elapsed.items()}, finalized=run["finalized"],
            failures=len(run["failures"]), proposals=len(run["proposals"]), executed=run["executed"],
            acceptedPlans=sum(not p["rejectedWholePlan"] for p in run["validation"]),
            confirmed=sum(f["confirmed"] for f in run["findings"]),
            injected=old["defectCount"], hits=old["hitCount"])
    save(dest/"paired.json", result)
    return result


if __name__ == "__main__":
    res = evaluate(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]))
    print("verified", len(res["boards"]), "boards")
