"""Pre-register the split, expected outcomes, paired protocol, model and metrics."""
from collections import Counter
from pathlib import Path
import hashlib
import sys

from fixtures_steps import cases, encode, shape
from run_steps import (HERE, LOCK, VERSION, read, require, sha, manifest, canonical, sources, legacy)
from staged import (StagedReview, make_card, missing_evidence, conflicts, stage_request, bucket)
from review_focus import Offline
from focused import circuit_again
from batch import signature


def history(archive):
    prev = HERE.parent/"holdout09"
    store = archive/"holdout09/private"
    indexed = read(archive/"fix_R1/patch/work/scripts/inputs09r1.json")
    integrated = archive/"integrated09"
    indexed.update({"integrated09/bench/"+k+".json":b["sha256"]
                    for k,b in read(integrated/"freeze.json")["inputs"].items()})
    require(all(sha(archive/path) == h for path,h in indexed.items()), "old input drift")
    past = [archive/p for p in indexed] + [archive/"filter09/two_returns.json"]
    seal = read(store/"seal.json")
    require(sha(store/"seal.json") == read(prev/"paired.json")["seal"] and
            sha(prev/"freeze.json") == seal["freeze"] and
            manifest(store/"measured") == seal["files"], "old archive drift")
    lock = read(prev/"freeze.json")
    require(sha(store/"prior.json") == lock["requestIndex"], "old request index")
    blocked = set(read(store/"prior.json"))
    for k,b in lock["boards"].items():
        path = prev/"boards"/(k+".json")
        require(sha(path) == b["sha256"], "old board changed")
        past.append(path)
        for r in read(store/"measured"/k/"review.json")["requests"]:
            blocked.add(canonical(r["request"]))
    require(len(past) == 48 and len(blocked) == 645, "incomplete history")
    return [read(p) for p in past], blocked


def check_board(board, labels):
    engine = StagedReview(encode(board), Offline())
    expected = {x["net"]:x for x in labels}
    for net in engine.view.nets:
        card = make_card(engine.view, net)
        task = legacy.classify(card)
        if task not in ("bus","power"):
            continue
        x = expected.pop(net)
        require(task == x["task"] and not missing_evidence(engine.view, card, task), "task evidence")
        require(set(x["allowed"]) == set(card["icPins" if task=="bus" else "supplyPins"]), "anchor drift")
        answer = dict(at=x["allowed"][0], count=x["count"], verdict=x["verdict"])
        parts = card["resistors" if task == "bus" else "capacitors"]
        require(not conflicts(card, answer) and bucket(len(parts)) == x["count"], "scenario mismatch")
        circuit_again(engine.view, card, task)
        for step in ("anchor","count","decide"):
            stage_request(card, step, dict(anchor=answer, count=answer))
    require(not expected, "uncovered nets")


def freeze(archive):
    past, blocked = history(archive)
    seen = {signature(b) for b in past}
    coarse = {shape(b) for b in past}
    boards, keys, raw = {}, {}, {}
    tasks, defects = Counter(), Counter()
    for i,(name,(board,labels)) in enumerate(cases().items()):
        sig, graph = signature(board), shape(board)
        require(sig not in seen and graph not in coarse, "duplicate topology "+name)
        seen.add(sig)
        coarse.add(graph)
        check_board(board, labels)
        raw[name] = encode(board)
        boards[name] = dict(hash=hashlib.sha256(raw[name]).hexdigest(), graph=graph,
                            order=["old","new"] if i%2 == 0 else ["new","old"])
        keys[name] = labels
        tasks.update(x["task"] for x in labels)
        defects.update(x["verdict"] for x in labels if x["verdict"] in legacy.CATEGORIES)
    require(tasks == dict(bus=24,power=12), "scope")
    store = archive/"steps09/private"
    require(not store.exists() and not LOCK.exists(), "previous run")
    store.mkdir(parents=True)
    (HERE/"boards").mkdir()
    for name, data in raw.items():
        (HERE/"boards"/(name+".json")).write_bytes(data)
    (HERE/"key.json").write_bytes(encode(keys))
    (store/"prior.json").write_bytes(encode(sorted(blocked)))
    lock = dict(version=VERSION, code=sources(), key=sha(HERE/"key.json"), boards=boards,
        prior=sha(store/"prior.json"), previousInputs=len(past), previousRequests=len(blocked),
        model=legacy.EXPECTED_MODEL, digest=legacy.EXPECTED_DIGEST, options=legacy.OPTIONS, think=False,
        retries=0, timeout=legacy.TIMEOUT, budget=dict(old=6,new=9), tasks=dict(tasks), defects=dict(defects),
        protocol="One pass each, order alternates per board. Only bus and power nets. Old focused final vs three new steps. No proposals, execution or resampling.",
        metric="All 36 paired nets. Both require IC pin and verdict, bus also requires count. Missing fails. Secondary: also require new capacitor count. Recall requires correct confirmed finding with matching category, net and pin. Board percentile bootstrap 10000 seed 42.")
    LOCK.write_bytes(encode(lock))
    print("freeze",sha(LOCK),tasks,defects,len(past),len(blocked))


if __name__ == "__main__":
    freeze(Path(sys.argv[1]))
