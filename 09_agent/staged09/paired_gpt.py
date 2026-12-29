"""Recode and reorder each of the 36 archived projections twice. Offline by default."""
import argparse
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"nominal09"))
from nominal_inputs import check, save, obj, sha, digest
from compact_review import archive
from exclusive_vote import build, decode
from limit_calls import one, sol


def variants(raw):
    pair = []
    for flip in (False, True):
        req, order, codes = build(raw, flip)
        wire = sol.body(dict(messages=req["messages"], format=req["format"]))
        check(len(wire) < 50000, "oversized review")
        pair.append((wire, order, codes))
    (p, a, x), (q, b, y) = pair
    check(p != q and set(a) == set(b) and sorted(x) == sorted(y), "mapping changed")
    check(all(i != j for i, j in zip(x, y)) and
          (len(a) == 1 or all(i != j for i, j in zip(a, b))), "fixed positions")
    return pair


def assess(pair, replies):
    votes = [decode(answer, order, codes) for (_, order, codes), answer in zip(pair, replies, strict=True)]
    first, second = votes
    n = len(pair[0][1])
    if not first or not second:
        return dict(devices=n, valid=False, agreed=0, identical=False)
    hits = sum(first[r] == second[r] for r in first)
    return dict(devices=n, valid=True, agreed=hits, identical=hits == n)


def run(history, folder, cap=0):
    check(type(cap) is int and 0 <= cap <= 72, "invalid call cap")
    records = archive(history)
    pairs = {key: variants(r["raw"]) for key, r in sorted(records.items())}
    requests = {sha(w): w for p in pairs.values() for w, _, _ in p}
    check(len(requests) == 72, "nonunique projections")
    spec = dict(model=sol.MODEL, effort=sol.EFFORT, script=digest(Path(__file__)),
                pairs={k: [sha(w) for w, _, _ in p] for k, p in pairs.items()})
    folder.mkdir(exist_ok=True, parents=True)
    path = folder/"contract.json"
    if not path.exists():
        save(path, spec)
    check(obj(path) == spec, "session changed")
    receipts = folder/"paired-receipts"
    started = {p.stem for p in receipts.glob("*.started")}
    check(started == {p.stem for p in receipts.glob("*.json")} <= requests.keys(), "reconcile prior calls")
    check(all((receipts/(k+".started")).read_text("ascii") == k for k in started), "marker drift")
    done = {k: one(receipts/(k+".json"), requests[k], False) for k in sorted(started)}
    check(cap <= len(requests)-len(done), "cap exceeds pending")
    for k in [k for k in requests if k not in done][:cap]:
        done[k] = one(receipts/(k+".json"), requests[k], True)
        print("confirmed", len(done), flush=True)
    results = {k: assess(p, [done[h]["answer"] for h in spec["pairs"][k]])
               for k, p in pairs.items() if set(spec["pairs"][k]) <= done.keys()}
    result = dict(planned=len(pairs), devices=sum(len(p[0][1]) for p in pairs.values()),
                  contract=digest(path), effort=sol.EFFORT, model=sol.MODEL,
                  snapshots=sorted({r["snapshot"] for r in done.values()}),
                  usage=sol.cost([x["usage"] for x in done.values()]),
                  comparable=sum(x["devices"] for x in results.values() if x["valid"]),
                  agreed=sum(x["agreed"] for x in results.values()),
                  identical=sum(x["identical"] for x in results.values()), results=results)
    log = folder/("snapshot-%02d.json" % len(done))
    if not log.exists():
        save(log, result)
    check(obj(log) == result, "receipt drift")
    print({k: v for k, v in result.items() if k != "results"})
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("history", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--cap", type=int, default=0, help="authorize this many new paid requests")
    run(**vars(parser.parse_args()))
