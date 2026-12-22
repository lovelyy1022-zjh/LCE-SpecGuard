"""Preflight for one fresh batch. Uses a local archive only for deduplication and evidence."""
from collections import Counter
import json
from pathlib import Path
import sys

from trial import HERE, LOCK, VERSION, code_hashes, require, sha, legacy, Catalog, FocusedReview, save
from batch import signature, canonical
from build import make_cases, encode
from review_focus import Offline, make_card
from focused import missing_evidence, filter_request, circuit_again, rating_again
from materials import SAMSUNG
from current.review import NANO
from run import read


def prepare(archive):
    store = archive/"integrated09/private"
    root = archive/"holdout09/private"
    index = archive/"fix_R1/patch/work/scripts/inputs09r1.json"
    require(sha(index) == "b9bee3d8839c26d4580f93b13e730a945ae6d1137eb01ebbdb84e1a648cac9d4", "old index")
    old = read(index)
    prev = archive/"integrated09"
    require(sha(prev/"freeze.json") == "5b81dd44bec5168224980acb281691f648e42347b744e56d0304200ba62c06d9", "old lock")
    freeze = read(prev/"freeze.json")
    old.update({"integrated09/bench/"+n+".json":m["sha256"] for n,m in freeze["inputs"].items()})
    require(all(sha(archive/p) == h for p,h in old.items()), "old sample drift")
    past = [archive/p for p in old] + [archive/"filter09/two_returns.json"]
    seen = {signature(read(p)) for p in past}
    history = set(freeze["previous"])
    require(sha(prev/"sealed_run.json") == "c33ce3e1734a84f018b25ace2252d94c3de3494904b11ee080fcd3d98c9af8d1", "old seal")
    for p,h in read(prev/"sealed_run.json")["records"].items():
        if p.endswith("/review.json"):
            f = prev/"measured"/p
            require(sha(f) == h, "historical record drift")
            history.update(canonical(r["request"]) for r in read(f)["requests"])
    sources = {item[0]:item[1] for item in SAMSUNG.values()}
    sources.update({k[:-1]+".html":v[1] for k,v in NANO.items()})
    require(all(sha(store/p) == h for p,h in sources.items()), "unverified materials")
    keys = read(HERE/"key.json")
    counts = Counter()
    boards = {}
    for name, (board, labels) in make_cases().items():
        path = HERE/"boards"/(name+".json")
        require(encode(board) == path.read_bytes() and keys[name] == dict(sha256=sha(path),labels=labels), "generation drift")
        sig = signature(board)
        require(sig not in seen and sha(path) not in old.values(), "prior topology "+name)
        seen.add(sig)
        counts.update(x["task"] for x in labels)
        boards[name] = dict(sha256=sha(path), signature=sig, count=len(labels), limit=7*len(board["nets"]))
        engine = FocusedReview(path.read_bytes(), Offline(), Catalog(store))
        expected = {(x["task"], x["net"], x.get("at")):x for x in labels}
        for net in engine.view.nets:
            card = make_card(engine.view, net)
            task = legacy.classify(card)
            if task == "input":
                info = engine.paths[net]
                filter_request(engine.view, info)
                for load in info["loads"]:
                    label = expected.pop(("input", net, load["at"]))
                    require(label["verdict"] == {"missing":"missing_input_capacitor","present":"BYPASS_PRESENT",
                            "unknown":"evidence_missing"}[load["state"]], "filter mismatch")
            if task in ("bus","power"):
                require(not missing_evidence(engine.view, card, task), "missing evidence")
                circuit_again(engine.view, card, task)
                label = expected.pop((task,net,None))
                require(set(label["allowed"]) == set(card["icPins" if task == "bus" else "supplyPins"]), "anchors")
                if task == "bus":
                    r = card["resistors"]
                    require(len(r) == int(label["count"]), "resistor count")
                    v = ("missing_pullup" if not r else "bad_resistor" if r[0]["ohms"] == 22000 else "compliant:pullup_present")
                else:
                    good = any(c["withinWindow"] and c["crossesReturnNet"] for c in card["capacitorScreening"]["perCapacitor"])
                    v = "BYPASS_PRESENT" if good else "missing_decoupling"
                require(v == label["verdict"], "bus/power mismatch")
            rows = engine.rating_rows(dict(facts=card, net=net, id="N1"))
            if rows:
                rating_again(rows)
            for row in rows:
                label = expected.pop(("rating",net,row["at"]))
                require(label["verdict"] == row["screen"], "rating mismatch")
        require(not expected, "uncovered items")
    require(len(boards) == len(keys) == 20 and counts == dict(input=30, rating=26, bus=16, power=8), "scope")
    root.mkdir(parents=True, exist_ok=False)
    save(root/"prior.json", sorted(history))
    save(LOCK, dict(version=VERSION, code=code_hashes(), boards=boards, key=sha(HERE/"key.json"),
        generator=sha(HERE/"build.py"), preflight=sha(HERE/"prepare.py"), materials=sources,
        priorInputs=len(past), priorRequests=len(history), requestIndex=sha(root/"prior.json"),
        model=legacy.EXPECTED_MODEL, digest=legacy.EXPECTED_DIGEST, options=legacy.OPTIONS,
        think=False, timeout=legacy.TIMEOUT, boardTimeout=legacy.SECONDS, retries=0, tasks=dict(counts),
        protocol="One pass. Up to one recheck per net and one for its rating parent. Only disputed input pins and ratings; bus/power conflicts or abstention with sufficient evidence. R2 for other nets. No execution.",
        metric="Paired first vs final accuracy across all 80 objects; require endpoint, verdict, applicable count and rating citation. Missing answers fail. Unknown controls separate. Verified confirmations on determinate tasks and legacy defect hits separate. Board bootstrap 10000 resamples, seed 42. No rescoring by best turn."))
    print("freeze", sha(LOCK), "prior", len(past), len(history), counts)


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
