"""Targeted strict no-template checks. Independent of the main holdout and its metrics."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]/"09_agent"
sys.path.insert(0, str(ROOT/"advance09"))
from advance_batch import version, b, read, stamp, obj, save, sha, check, digest
from advance_repair import cycle, confirm
from advance_grade import classes, inventory, score
from advance09.sources import fresh_advance as source
from strict_trials import variants


def code(manifest):
    return dict(engine=sha(b._pack(version())), cases=digest(ROOT/"staged_extra09/strict_trials.py"),
                manifest=digest(manifest), run=digest(Path(__file__)))


def freeze(folder, root, manifest):
    before = code(manifest)
    projects = obj(manifest)["projects"]
    contracts, inputs, answers = {}, {}, {}
    root.mkdir(parents=True)
    for index, row in enumerate(projects, 1):
        name = row["id"]
        check(name == "s%02d" % index, "invalid board name")
        source.verify_links(row)
        files = {path: source.main.read_checked(folder, row, path, ref)
                 for path, ref in source.entries(row)}
        pair = {k: files["board."+k] for k in ("brd", "sch")}
        check(source.main.base.patterns(pair["brd"]) == row["patterns"], "board version")
        raw = source.read_assembly(folder, row)
        sides = source.read_placements(folder, row)
        contracts[name] = dict(revision=row["commit"], assembly=sha(raw), placements=stamp(sides),
                               original=stamp(pair))
        production = root/"assembly"/name
        production.mkdir(parents=True)
        for key, data in {**sides, "bom": raw}.items():
            (production/key).write_bytes(data)
        b._write_pair(root/"answers"/name, pair)
        count = 0
        for kind, current, truth in variants(pair):
            key = sha(b._pack(stamp(current)))[:24]
            check(key not in inputs, "duplicate case")
            answers[key] = dict(kind=kind, truth=truth)
            inputs[key] = dict(board=name, files=b._write_pair(root/"inbox"/key, current))
            count += kind == "lost"
        check(count, "no strictly unique target")
    check(inputs and before == code(manifest), "cohort drift")
    save(root/"answers"/"labels.json", answers)
    save(root/"sealed.json", dict(inputs=inputs, contracts=contracts, code=before,
                                  answers=digest(root/"answers"/"labels.json")))


def solve(root, manifest, run=False):
    spec = obj(root/"sealed.json")
    check(spec["code"] == code(manifest), "wrong protocol")
    lock = {}
    for key, task in sorted(spec["inputs"].items()):
        pair = read(root/"inbox"/key)
        name = task["board"]
        req = spec["contracts"][name]
        assembly = root/"assembly"/name
        raw = (assembly/"bom").read_bytes()
        sides = {k: (assembly/k).read_bytes() for k in req["placements"]}
        check(stamp(pair) == task["files"] and stamp(sides) == req["placements"]
              and sha(raw) == req["assembly"], "input drift")
        lock[key] = (cycle if run else confirm)(root/key, pair, raw, sides)
    decision = dict(lock=lock, sealed=digest(root/"sealed.json"))
    if run:
        save(root/"locked.json", decision)
    check(decision == obj(root/"locked.json"), "trial drift")
    return spec


def grade(root, manifest):
    spec = solve(root, manifest)
    path = root/"answers"/"labels.json"
    check(digest(path) == spec["answers"], "answer drift")
    labels = obj(path)
    rows = []
    for key, task in sorted(spec["inputs"].items()):
        name = task["board"]
        reference = b._seal_read(root/"answers"/name, spec["contracts"][name]["original"])
        doc = b._parse(reference)
        row = dict(labels[key], board=name, id=key)
        if row["truth"]:
            check(classes(doc)[row["truth"][0][5:]]["templateFree"], "wrong stratum")
        view, base, cache = b._view(doc)[0], inventory(doc), {}
        for arm in "ABC":
            row[arm] = score(root/key/arm, reference, view, doc, base, row["truth"], cache)
        rows.append(row)
        print(name, row["kind"], row["C"]["hits"], row["C"]["geometryReason"], row["C"]["reasons"],
              row["C"]["ok"])
    check(solve(root, manifest) == spec, "post-check")
    report = dict(rows=rows, contracts=spec["contracts"], lock=digest(root/"locked.json"),
                  code=spec["code"], modelCalls=0)
    if not (root/"report.json").exists():
        save(root/"report.json", report)
    check(obj(root/"report.json") == report, "changed score")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("root", type=Path)
    cli.add_argument("--manifest", type=Path, default=ROOT/"advance09/sources/supplement.json")
    cli.add_argument("--recount", action="store_true")
    args = cli.parse_args()
    if not args.recount:
        freeze(args.folder, args.root, args.manifest)
        solve(args.root, args.manifest, True)
    grade(args.root, args.manifest)
