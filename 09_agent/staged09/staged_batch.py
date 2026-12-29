"""Freeze and run on independent copies. The solve path has no reference-file reads."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import argparse
import re
from position_scan import HERE, sha, save, check, obj, read
from staged_repair import process, confirm, stamp
from nominal_inputs import b, SEED, provenance, digest, core, inject

ARMS = ("A", "B", "C")


def version():
    from nominal_inputs import HERE as old
    prior = {"nominal/"+n: v for n, v in provenance().items()}
    prior.update({"core/"+n: v for n, v in core().items()})
    for target in (old, HERE):
        for p in target.rglob("*"):
            if (p.is_file() and p.name != "fetch_archive.py" and not p.name.startswith("test_") and
                    (p.suffix == ".py" or p.name in {"sources.json", "models.json", "protocol.md"})):
                prior[p.relative_to(HERE.parent).as_posix()] = digest(p)
    return prior


def freeze(sources, root, workers):
    from staged09.sources import fresh_staged as f
    rows = {p["id"]: p for p in f.projects()}
    before = version()
    inputs = f.read_pairs(sources)
    check(len(rows) == 12 and rows.keys() == inputs.keys(), "cohort changed")
    root.mkdir(parents=True)
    truth = dict(seed=SEED, originals={}, cases={})
    jobs, registry = {}, {}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        batches = pool.map(inject, [(root, n, inputs[n]) for n in sorted(inputs)])
        for n, (origin, files, batch) in zip(sorted(inputs), batches, strict=True):
            row = rows[n]
            check(len(batch) == 24 and not jobs.keys() & batch.keys() and
                  origin not in truth["originals"], "duplicate case or source")
            check(files == {side: row["files"][side]["sha256"] for side in b._EXT}, "board identity")
            truth["originals"][origin] = files
            truth["cases"].update(batch)
            raw = f.read_assembly(sources, row)
            sides = f.read_placements(sources, row)
            check(set(sides) <= {"front", "back"} and sha(raw) == row["assembly"]["sha256"], "assembly")
            directory = root/"production"/n
            directory.mkdir(parents=True)
            for key, data in {**sides, "bom": raw}.items():
                (directory/key).write_bytes(data)
            registry[n] = dict(revision=row["commit"], assembly=sha(raw), placements=stamp(sides))
            for key, item in batch.items():
                jobs[key] = dict(board=n, files=item["files"])
    private = b._pack(truth)
    (root/"truth"/"manifest.json").write_bytes(private)
    check(version() == before and len(jobs) == 288, "freeze changed")
    save(root/"freeze.json", dict(seed=SEED, jobs=jobs, contracts=registry, code=before, seal=sha(private)))
    print("sealed", digest(root/"freeze.json"), len(jobs), flush=True)


def frozen(root):
    inputs = obj(root/"freeze.json")
    check(inputs["seed"] == SEED and version() == inputs["code"] and len(inputs["jobs"]) == 288,
          "protocol drift")
    return inputs


def job(root, key, task, contract, run):
    check(re.fullmatch(r"[a-f0-9]{24}", key) and re.fullmatch(r"[A-Za-z0-9_-]+", task["board"]), "id")
    pair = read(root/"inbox"/key)
    check(stamp(pair) == task["files"], "input changed")
    directory = root/"production"/task["board"]
    raw = (directory/"bom").read_bytes()
    sides = {k: (directory/k).read_bytes() for k in ("front", "back") if (directory/k).exists()}
    check(sha(raw) == contract["assembly"] and stamp(sides) == contract["placements"],
          "wrong assembly files")
    output = root/"trials"/key
    if run:
        output.mkdir()
    result = {}
    for arm in ARMS:
        path = output/arm
        evidence = sides if arm == "C" else {}
        if run:
            process(pair, raw, path, reverse=arm=="A", extend=True, sides=evidence)
        confirm(path, pair, raw, evidence)
        result[arm] = digest(path/"audit.json")
    check(read(root/"inbox"/key) == pair, "input touched")
    return result


def dispatch(args):
    return job(*args)


def seal(root, workers, run=False):
    inputs = frozen(root)
    path = root/"locked.json"
    if run:
        (root/"trials").mkdir()
    else:
        check(path.is_file(), "solve all copies first")
    keys = sorted(inputs["jobs"])
    check(set(keys) == {p.name for p in (root/"inbox").iterdir()}, "inbox drift")
    tasks = [(root, key, j, inputs["contracts"][j["board"]], run)
             for key in keys for j in [inputs["jobs"][key]]]
    decisions = {}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for key, result in zip(keys, pool.map(dispatch, tasks), strict=True):
            decisions[key] = result
            if run and len(decisions) % 12 == 0:
                print("sealed cases", len(decisions), flush=True)
    check(inputs == frozen(root), "source drift")
    contract = dict(votes=decisions, inputs=digest(root/"freeze.json"))
    if run:
        save(path, contract)
    check(obj(path) == contract, "audit drift")
    print("locked", digest(path), flush=True)
    return inputs


if __name__ == "__main__":
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("mode", choices=["freeze", "solve", "verify", "grade"])
    p.add_argument("root", type=Path)
    p.add_argument("--sources", type=Path)
    p.add_argument("--workers", type=int, choices=range(1, 13), default=5)
    a = p.parse_args()
    if a.mode == "freeze":
        freeze(a.sources, a.root, a.workers)
    elif a.mode == "grade":
        from stage_grade import grade
        grade(a.root, a.workers)
    else:
        seal(a.root, a.workers, a.mode == "solve")
