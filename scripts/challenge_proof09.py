"""Supplementary no-peer fault injections, independently locked and never pooled with proof09."""
from argparse import ArgumentParser
from concurrent.futures import ProcessPoolExecutor
from copy import deepcopy
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]/"09_agent/proof09"))
from proof_batch import (b, read, obj, sha, stamp, digest, save, check, version, dispatch, ARMS)
from proof_grade import classes, board
from proof_recount import group_stats
from proof09.sources import fresh_proof as sources

SEED = "peer-proof-v1"


def signature():
    return dict(rules=version(), challenge=digest(HERE))


def variants(pair):
    doc = b._parse(pair)
    fingerprint = sha(b._pack([sha(pair[k]) for k in b._EXT]))
    labels = classes(doc)
    refs = sorted(b._targets(doc))
    for ref in refs:
        if not (labels[ref]["noPeer"] or labels[ref]["templateFree"]):
            continue
        choices = [r for r in refs if r != ref]
        for mode in (["", "common", "value"] if len(choices) >= 2 else [""]):
            rng = random.Random(f"{SEED}/{fingerprint}/{ref}/{mode}")
            trial = deepcopy(doc)
            sites = [b._inject(trial, ref, "lost", rng)]
            if mode:
                value, pad = rng.sample(choices, 2)
                sites += [b._inject(trial, value, mode, rng, high=bool(rng.getrandbits(1))),
                          b._inject(trial, pad, "open", rng)]
            key = "-".join(s.split(":")[0] for s in sites)
            yield b._serialize(trial), sites, key


def projects(path):
    pairs = sources.read_pairs(path)
    for row in sources.projects():
        key = row["id"]
        yield key, pairs[key], sources.read_assembly(path,row), sources.read_placements(path,row), row["commit"]


def freeze(root, inputs, excluded):
    root.mkdir(parents=True)
    before = signature()
    jobs, contracts, cases, originals, overlaps = {}, {}, {}, {}, []
    for code, pair, bill, placements, revision in inputs:
        records = list(variants(pair))
        if not records:
            continue
        original = sha(b._pack([sha(pair[k]) for k in b._EXT]))
        check(original not in originals and code not in contracts, "duplicate source")
        originals[original] = b._write_pair(root/"truth"/"originals"/original, pair)
        d = root/"production"/code
        d.mkdir(parents=True)
        for name, payload in {**placements, "bom": bill}.items():
            (d/name).write_bytes(payload)
        contracts[code] = dict(assembly=sha(bill), placements=stamp(placements), revision=revision)
        for payload, sites, kind in records:
            key = sha(b._pack([sha(payload[k]) for k in b._EXT]))[:24]
            if key in excluded:
                overlaps.append(key)
                continue
            check(key not in cases, "duplicate case")
            files = b._write_pair(root/"inbox"/key, payload)
            jobs[key] = dict(board=code, files=files)
            cases[key] = dict(sites=sites, group="challenge", board=code, kind=kind, origin=original, files=files)
    check(jobs and before == signature(), "empty challenge or rule drift")
    manifest = root/"truth"/"manifest.json"
    save(manifest,dict(cases=cases,originals=originals))
    save(root/"freeze.json",dict(seed=SEED, seal=digest(manifest), code=before, jobs=jobs,
                                  contracts=contracts, excluded=sorted(overlaps)))
    print("excluded",len(overlaps),"new",len(jobs),flush=True)


def seal(root, run=False):
    data = obj(root/"freeze.json")
    lock = root/"locked.json"
    check(data["code"] == signature() and data["seed"] == SEED, "protocol changed")
    if run:
        (root/"trials").mkdir()
    else:
        check(lock.is_file(), "missing decisions")
    tasks = [(root,k,v,data["contracts"][v["board"]],run) for k,v in sorted(data["jobs"].items())]
    with ProcessPoolExecutor(2) as pool:
        votes = dict(zip(sorted(data["jobs"]),pool.map(dispatch,tasks),strict=True))
    record = dict(votes=votes, freeze=digest(root/"freeze.json"))
    check(obj(root/"freeze.json") == data and data["code"] == signature(), "changed input")
    if run:
        save(lock,record)
    check(obj(lock) == record,"changed trial")
    return data


def grade(root):
    data = seal(root)
    path = root/"truth"/"manifest.json"
    check(digest(path) == data["seal"], "answer drift")
    ref = obj(path)
    check(set(ref["cases"]) == set(data["jobs"]), "wrong routing")
    rows = []
    for orig, files in ref["originals"].items():
        items = [dict(v,id=k) for k,v in ref["cases"].items() if v["origin"]==orig]
        if items:
            rows.extend(board((root,items,files)))
    check(all(x["noPeer"] or x["templateFree"] for x in rows), "wrong stratum")
    check(data == seal(root), "recheck")
    groups = dict(all=rows, triple=[r for r in rows if len(r["truth"])==3],
                  strict=[r for r in rows if r["templateFree"]])
    result = dict(rows=rows, lock=digest(root/"locked.json"), freeze=digest(root/"freeze.json"),
                  excluded=data["excluded"], code=digest(HERE), contracts=data["contracts"],
                  metrics={k:{a:group_stats(v,a) for a in ARMS} for k,v in groups.items()})
    target = root/"report.json"
    if not target.exists():
        save(target,result)
    check(obj(target)==result,"score changed")
    for k in groups:
        for a,m in result["metrics"][k].items():
            print(k,a,{s:m[s] for s in ("cases","rebuilt","correct","repaired","misrepair","poseMatches")})


if __name__ == "__main__":
    parser = ArgumentParser(allow_abbrev=False)
    parser.add_argument("mode", choices=["freeze", "solve", "grade"])
    parser.add_argument("root",type=Path)
    parser.add_argument("--sources",type=Path)
    parser.add_argument("--main",type=Path)
    args = parser.parse_args()
    if args.mode == "freeze":
        main = obj(args.main/"freeze.json")
        check(main["code"]==version(), "wrong primary study")
        freeze(args.root, projects(args.sources), main["jobs"])
    if args.mode == "solve":
        seal(args.root,True)
    if args.mode == "grade":
        grade(args.root)
