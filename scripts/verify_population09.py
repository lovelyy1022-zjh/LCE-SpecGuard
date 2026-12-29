"""Independent inventory veto for the post-study replay. Never release or edit a production board."""
from pathlib import Path
import argparse
from collections import Counter
import re
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]/"09_agent"/"iterate_extra09"))
from evidence_replay import sha, stamp, read, digest, obj, save, check, revision, rails, frozen, gate


def unaccounted(pair, bill):
    """Conflicted procurement records do not turn fitted parts into DNPs."""
    doc = rails.anchors.parse_pair(pair)
    support = []
    for domain, selector in (("sch", ".//parts/part"), ("brd", ".//elements/element")):
        support.append(Counter(x.get("name") for x in doc[domain].findall(selector)))
    population = set(bill) | set(support[0]) | set(support[1])
    gaps = []
    for ref in population:
        if not ref or not re.fullmatch(r"[RC]\d+[a-zA-Z]?", ref):
            continue
        item = bill.get(ref, {})
        if item.get("dnp") and not (set(item["conflicts"])-{"not_fitted"}):
            continue
        if any(counts[ref] != 1 for counts in support):
            gaps.append(ref)
    return sorted(gaps)


def screen(root, prior, output):
    f = frozen(root)
    before = obj(root/"locked.json")
    suggestions = obj(prior/"decisions.json")
    check(suggestions["code"] == revision() and suggestions["lock"] == digest(root/"locked.json")
          and before["inputs"] == digest(root/"freeze.json") and
          suggestions["rows"].keys() == f["jobs"].keys(), "study drift")
    output.mkdir(parents=True)
    decisions = {}
    bills = {}
    for key, task in f["jobs"].items():
        base = root/"trials"/key/"C"
        check(digest(base/"audit.json") == before["votes"][key]["C"], "vote changed")
        log = obj(base/"audit.json")
        additional = suggestions["rows"][key]["further"]
        if not log["written"] and not additional:
            continue
        check(not (log["written"] and additional), "duplicate candidate")
        pair = read(prior/"further"/key if additional else base/"accepted")
        check(stamp(pair) == log["files"] and pair == read(base/"preview"), "candidate drift")
        board = task["board"]
        if board not in bills:
            raw = (root/"production"/board/"bom").read_bytes()
            check(sha(raw) == f["contracts"][board]["assembly"], "BOM drift")
            bills[board] = rails.load(raw)
        gaps = unaccounted(pair, bills[board])
        if not gaps:
            saved = gate.snapshot(output/key, pair)
            check(pair == saved and not unaccounted(saved, bills[board]), "inventory not stable")
        decisions[key] = dict(gaps=gaps, extra=additional, allowed=not gaps, files=stamp(pair))
    save(output/"votes.json", dict(rule=digest(HERE), lock=suggestions["lock"],
                                   proposed=digest(prior/"decisions.json"), decisions=decisions))


def recount(root, prior, output):
    data = obj(root/"report.json")
    votes = obj(output/"votes.json")
    check(votes["rule"] == digest(HERE) and votes["lock"] == data["lock"] and
          votes["proposed"] == digest(prior/"decisions.json"), "protocol drift")
    replay = obj(prior/"summary.json")
    extra = {r["id"] for r in replay["changes"] if r["additional"]}
    check(set(votes["decisions"]) == extra | {r["id"] for r in data["rows"] if r["C"]["written"]},
          "case inventory")
    rows = []
    for r in data["rows"]:
        key = r["id"]
        if key not in votes["decisions"]:
            continue
        v = votes["decisions"][key]
        check(v["extra"] == (key in extra) and v["allowed"] == (not v["gaps"]), "veto drift")
        if v["allowed"]:
            check(stamp(read(output/key)) == v["files"] and
                  read(output/key) == read(root/"trials"/key/"C"/"preview"), "changed result")
        rows.append(dict(id=key, board=r["board"], group=r["group"], missing=len(v["gaps"]),
                         additional=v["extra"], allowed=v["allowed"], correct=r["C"]["correct"]))
    report = dict(postStudy=True, production=False, rule=digest(HERE), votes=digest(output/"votes.json"),
                  lock=data["lock"], candidates=rows)
    if not (output/"report.json").exists():
        save(output/"report.json", report)
    check(obj(output/"report.json") == report, "drift")
    print(Counter((r["group"],r["additional"],r["allowed"],r["correct"]) for r in rows))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("root","prior","output"):
        p.add_argument(name,type=Path)
    p.add_argument("--recount",action="store_true")
    args = p.parse_args()
    if not args.recount:
        screen(args.root,args.prior,args.output)
    recount(args.root,args.prior,args.output)
