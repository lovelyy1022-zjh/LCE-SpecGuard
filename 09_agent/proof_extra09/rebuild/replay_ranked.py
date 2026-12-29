"""Retrospective candidate audit. Main no-peer and challenge sets remain separate."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]/"proof09"), str(HERE.parents[1])]
from proof_repair import load, read, obj, normalize, save, check, sha, gate, stamp
from proof_batch import digest
from proof_extra09.rebuild import ranked_land as engine


def source(root):
    d, f = obj(root/"report.json"), obj(root/"freeze.json")
    check(all(d[key] == digest(root/name) for key, name in (
        ("freeze", "freeze.json"), ("lock", "locked.json"))), "unbound source")
    rows = [r for r in d["rows"] if any(t.startswith("lost:") for t in r["truth"])
            and (r["group"] == "challenge" or (r["group"] == "main" and r["noPeer"]))]
    return f, rows


def before(root, frozen, key):
    job = frozen["jobs"][key]
    path = root/"production"/job["board"]
    data = (path/"bom").read_bytes()
    check(sha(data) == frozen["contracts"][job["board"]]["assembly"], "changed manifest")
    folder = root/"trials"/key
    audit = obj(folder/"C"/"audit.json")
    pair = read(root/"inbox"/key)
    check(stamp(pair) == job["files"] == audit["input"], "changed input")
    bill = load(normalize(data))
    edits = []
    for event in audit["journal"]:
        if "geometry" in event:
            ref = event["geometry"].get("ref")
            if ref in bill and event.get("registration"):
                bill[ref]["placement"] = event["registration"]
            return pair, bill, ref, edits
        if event["kept"]:
            pair = read(folder/"candidate"/event["stage"])
            check(stamp(pair) == event["files"], "checkpoint drift")
            edits.extend(event["actions"])
    return pair, bill, None, edits


def solve(root, out):
    f, rows = source(root)
    out.mkdir()
    locks = {}
    for row in rows:
        key = row["id"]
        pair, bill, ref, edits = before(root, f, key)
        updated, note = engine.preview(pair, bill, ref) if ref else (
            None, dict(choices=[], approved=False, selected=None, reason="unresolved reference"))
        check(not note["approved"], "no release")
        if updated:
            saved = gate.snapshot(out/key, updated)
            check(engine.undo(pair, saved, bill, ref) == pair, "reverse delta")
            check(engine.conserved(read(root/"inbox"/key), saved, edits+["lost:"+ref]), "unselected")
        locks[key] = dict(note=note, files=stamp(updated) if updated else {}, edits=edits, ref=ref)
    save(out/"locked.json", dict(votes=locks, report=digest(root/"report.json"),
                                engine=digest(HERE/"ranked_land.py"), script=digest(Path(__file__))))
    print("locked", root.name, len(locks), digest(out/"locked.json"), flush=True)


def grade(root, out):
    from proof_grade import pose_hit, b
    from stage_grade import part
    from reblind09 import equivalence
    f, rows = source(root)
    lock = obj(out/"locked.json")
    check(set(lock["votes"]) == {r["id"] for r in rows}, "incomplete decisions")
    check(lock["engine"] == digest(HERE/"ranked_land.py") and lock["script"] == digest(Path(__file__))
          and lock["report"] == digest(root/"report.json"), "changed solve")
    path = root/"truth"/"manifest.json"
    check((sha(path.read_bytes()) if root.name == "main" else digest(path)) == f["seal"], "changed labels")
    truth = obj(root/"truth"/"manifest.json")
    scores = []
    for r in rows:
        k = r["id"]
        response = lock["votes"][k]
        note = response["note"]
        entry = truth["cases"][k]
        check(not note["approved"] and entry["sites"] == r["truth"] and entry["board"] == r["board"],
              "wrong labels or approval")
        ref, = [t[5:] for t in entry["sites"] if t.startswith("lost:")]
        gold = b._seal_read(root/"truth"/"originals"/entry["origin"], truth["originals"][entry["origin"]])
        doc = b._parse(gold)
        chosen = note["selected"]
        hit = same = False
        if response["files"]:
            pair = read(out/k)
            start, bill, target, prior_edits = before(root, f, k)
            check(prior_edits == response["edits"] and target == ref, "different checkpoint")
            check(engine.conserved(start, pair, ["lost:"+ref]), "unselected drift")
            check(stamp(pair) == response["files"] and response["ref"] == ref, "changed output")
            hit = part(doc, b._parse(pair), ref)["both"]
            same = equivalence.assess(gold, pair, entry["sites"])["equivalent"]
        scores.append(dict(id=k, board=r["board"], truth=entry["sites"], previous=r["C"]["rebuilt"],
                           choices=len(note["choices"]), offered=bool(response["files"]), reason=note["reason"],
                           pool=pose_hit(doc, ref, note["choices"]),
                           first=chosen is not None and pose_hit(doc, ref, [note["choices"][chosen]]),
                           rebuilt=hit, wholePreview=same, written=False))
    result = dict(lock=digest(out/"locked.json"), rows=scores,
                  summary={k:sum(r[k] for r in scores) for k in
                           ("previous", "pool", "first", "offered", "rebuilt", "wholePreview", "written")})
    if not (out/"score.json").exists():
        save(out/"score.json", result)
    check(obj(out/"score.json") == result, "grade drift")
    print(root.name, result["summary"], flush=True)


if __name__ == "__main__":
    source_base, destination = map(Path, sys.argv[1:])
    if not destination.exists():
        destination.mkdir(parents=True)
        for name in ("extension", "peer", "main"):
            solve(source_base/name, destination/name)
    for name in ("extension", "peer", "main"):
        grade(source_base/name, destination/name)
