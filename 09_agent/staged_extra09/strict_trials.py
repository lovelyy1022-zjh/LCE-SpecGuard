"""Purpose-selected, strict no-template test. The source groups are never pooled."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
import argparse
import random
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/"staged09"))
from staged_batch import b, stamp, read, check, obj, save, digest, process, confirm, sha, version
from stage_grade import score, inventory, classes
import extra_sources as sources


def code():
    return dict(base=sha(b._pack(version())), driver=digest(Path(__file__)),
                sources=digest(HERE/"extra_sources.py"))


def variants(pair):
    doc = b._parse(pair)
    labels = classes(doc)
    refs = b._targets(doc)
    yield "clean", b._serialize(doc), []
    for ref in sorted(refs):
        if not labels[ref]["templateFree"]:
            continue
        rng = random.Random(sha(pair["sch"])+"/"+ref)
        for mode in (["lost", "lost-common-open"] if len(refs) >= 3 else ["lost"]):
            target = deepcopy(doc)
            sites = [b._inject(target, ref, "lost", rng)]
            if mode != "lost":
                a, z = rng.sample(sorted(set(refs)-{ref}), 2)
                sites.extend([b._inject(target, a, "common", rng), b._inject(target, z, "open", rng)])
            yield mode, b._serialize(target), sites


def freeze(folder, root, group):
    before = code()
    pairs = sources.read_pairs(folder, group)
    root.mkdir(parents=True)
    labels, jobs, contracts = {}, {}, {}
    for row in sources.projects(group):
        n = row["id"]
        pair = pairs[n]
        raw = sources.read_assembly(folder, row)
        sides = sources.read_placements(folder, row)
        contracts[n] = dict(revision=row["commit"], assembly=sha(raw), placements=stamp(sides),
                            originals=stamp(pair))
        production = root/"production"/n
        production.mkdir(parents=True)
        for name, value in {**sides, "bom": raw}.items():
            (production/name).write_bytes(value)
        b._write_pair(root/"truth"/n, pair)
        count = 0
        for kind, data, truth in variants(pair):
            key = sha(b._pack(stamp(data)))[:24]
            check(key not in jobs, "duplicate")
            labels[key] = dict(kind=kind, truth=truth)
            jobs[key] = dict(board=n, files=b._write_pair(root/"inbox"/key, data))
            count += kind == "lost"
        check(count > 0, "no qualifying reference")
    check(jobs and before == code(), "source or rule drift")
    save(root/"truth"/"key.json", labels)
    save(root/"freeze.json", dict(jobs=jobs, contracts=contracts, rules=before, group=group,
                                   labels=digest(root/"truth"/"key.json")))
    print("frozen", group, len(jobs), digest(root/"freeze.json"), flush=True)


def solve(root, live):
    f = obj(root/"freeze.json")
    check(f["rules"] == code(), "rules changed")
    sealed = {}
    for key, job in sorted(f["jobs"].items()):
        pair = read(root/"inbox"/key)
        n = job["board"]
        contract = f["contracts"][n]
        base = root/"production"/n
        sides = {side: (base/side).read_bytes() for side in contract["placements"]}
        raw = (base/"bom").read_bytes()
        check(stamp(sides) == contract["placements"] and sha(raw) == contract["assembly"]
              and stamp(pair) == job["files"], "wrong evidence")
        for arm, poses in (("B", {}), ("C", sides)):
            target = root/(key+arm)
            if live:
                process(pair, raw, target, extend=True, sides=poses)
            confirm(target, pair, raw, poses)
            sealed[key+arm] = digest(target/"audit.json")
    lock = dict(records=sealed, batch=digest(root/"freeze.json"))
    if live:
        save(root/"lock.json", lock)
    check(lock == obj(root/"lock.json"), "copy drift")
    return f


def grade(root):
    f = solve(root, False)
    check(digest(root/"truth"/"key.json") == f["labels"], "labels")
    labels = obj(root/"truth"/"key.json")
    rows = []
    for key, item in sorted(f["jobs"].items()):
        n = item["board"]
        gold = b._seal_read(root/"truth"/n, f["contracts"][n]["originals"])
        d = b._parse(gold)
        base, view = inventory(d), b._view(d)[0]
        row = dict(labels[key], board=n, id=key)
        if row["truth"]:
            check(classes(d)[row["truth"][0][5:]]["templateFree"], "misclassified")
        cache = {}
        for arm in "BC":
            row[arm] = score(root/(key+arm), gold, view, d, base, row["truth"], cache)
        rows.append(row)
    check(solve(root, False) == f, "input drift")
    report = dict(rows=rows, group=f["group"], lock=digest(root/"lock.json"), rules=f["rules"],
                  contracts=f["contracts"], modelCalls=0)
    if not (root/"report.json").exists():
        save(root/"report.json", report)
    check(obj(root/"report.json") == report, "result drift")
    for arm in "BC":
        print(arm, Counter((r["kind"], r[arm]["rebuilt"], r[arm]["written"], r[arm]["ok"],
                            r[arm]["geometryReason"]) for r in rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("root", type=Path)
    parser.add_argument("group", choices=("fresh", "development", "course"))
    parser.add_argument("--recount", action="store_true")
    args = parser.parse_args()
    if not args.recount:
        freeze(args.folder, args.root, args.group)
        solve(args.root, True)
    check(obj(args.root/"freeze.json")["group"] == args.group, "wrong group")
    grade(args.root)
