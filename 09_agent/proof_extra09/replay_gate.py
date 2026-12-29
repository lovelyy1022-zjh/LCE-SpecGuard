"""Post-unseal replay of a new gate on the exact frozen previews. No new repairs."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import argparse
from copy_guard import decide, normalize, obj, check, save, stamp, read, sha, gate, HERE
from proof_batch import frozen, digest


def version():
    return {f:digest(HERE/f) for f in ("copy_guard.py","verified_marking.py","contacts/hold_review.py",
                                      "replay_gate.py")}


def case(args):
    root, output, key, job, contract, receipt, write = args
    trial = root/"trials"/key
    folder = root/"production"/job["board"]
    pair, data = read(root/"inbox"/key), (folder/"bom").read_bytes()
    sides = {p.name:p.read_bytes() for p in folder.iterdir() if p.name != "bom"}
    check(stamp(pair)==job["files"] and stamp(sides)==contract["placements"] and
          sha(data)==contract["assembly"], "changed job")
    path = trial/"C"/"audit.json"
    check(digest(path)==receipt, "unsealed vote")
    plan = obj(path)
    verdict, candidate = decide(trial/"candidate",pair,normalize(data),sides,plan)
    if plan["preview"]:
        check(candidate==read(trial/"C"/"preview"),"preview changed")
    dest = output/"copies"/key
    if write and verdict["allow"]:
        gate.snapshot(dest,candidate)
    check(dest.exists()==verdict["allow"] and (not dest.exists() or read(dest)==candidate),
          "copy changed")
    return dict(verdict, original=plan["written"], files=stamp(candidate))


def replay(root, output, write):
    code = version()
    inputs = frozen(root)
    path = root/"locked.json"
    seal = digest(path)
    locked = obj(path)
    check(locked["inputs"] == digest(root/"freeze.json") and locked["votes"].keys() == inputs["jobs"].keys(),
          "wrong source binding")
    if write:
        (output/"copies").mkdir(parents=True)
    jobs = [(root,output,k,v,inputs["contracts"][v["board"]],locked["votes"][k]["C"],write)
            for k,v in sorted(inputs["jobs"].items())]
    with ProcessPoolExecutor(6) as workers:
        votes = dict(zip(sorted(inputs["jobs"]),workers.map(case,jobs),strict=True))
    payload = dict(version=code, parent=seal, votes=votes)
    check(code==version() and inputs==frozen(root) and seal==digest(path), "rule drift")
    check({p.name for p in (output/"copies").iterdir()} == {k for k,r in votes.items() if r["allow"]},
          "unexpected output")
    lock = output/"decisions.json"
    if write:
        save(lock,payload)
    check(obj(lock)==payload,"gate drift")
    print("gate",digest(lock),flush=True)
    return payload


def grade(root, output):
    sealed = replay(root,output,False)
    from reblind09 import equivalence
    from proof_batch import b
    path = root/"truth"/"manifest.json"
    check(sha(path.read_bytes())==frozen(root)["seal"], "changed reference")
    truth = obj(path)
    report = obj(root/"report.json")
    check(report["lock"]==sealed["parent"],"wrong comparison")
    rows = []
    for row in report["rows"]:
        k = row["id"]
        v, original = sealed["votes"][k], row["C"]
        check(v["original"]==original["written"], "wrong baseline")
        if v["allow"]:
            unit = truth["cases"][k]
            origin = unit["origin"]
            gold = b._seal_read(root/"truth"/"originals"/origin,truth["originals"][origin])
            copy = b._seal_read(output/"copies"/k,v["files"])
            check(equivalence.assess(gold,copy,unit["sites"])["equivalent"] == original["correct"],
                  "changed equivalence")
        rows.append(dict(id=k,group=row["group"],prior=v["original"],allow=v["allow"],
                         correct=original["correct"],holds=v["holds"],lifted=v["lifted"],evidence=v["evidence"]))
    result = dict(version=sealed["version"],lock=digest(output/"decisions.json"),parent=sealed["parent"],rows=rows)
    dest = output/"replay.json"
    if not dest.exists():
        save(dest,result)
    check(obj(dest)==result,"changed score")
    for g in ("main","residual"):
        subset = [r for r in rows if r["group"]==g]
        print(g, "allow, wrong, rejected correct, total correct",
              sum(r["allow"] for r in subset),sum(r["allow"] and not r["correct"] for r in subset),
              sum(not r["allow"] and r["correct"] for r in subset),sum(r["correct"] for r in subset))


if __name__ == "__main__":
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("mode",choices=["decide","grade"])
    p.add_argument("main",type=Path)
    p.add_argument("output",type=Path)
    args = p.parse_args()
    if args.mode=="decide":
        replay(args.main,args.output,True)
    else:
        grade(args.main,args.output)
