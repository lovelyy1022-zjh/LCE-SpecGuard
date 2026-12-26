"""Post-seal scan of the clean copies. No prediction or API calls."""
from pathlib import Path
from collections import Counter
import argparse
import json
from role_driver import repair_lock, check, obj, final_snapshot, verify
from role_inputs import b, analyze, sha, save
from role_engine import sweep,role_spice
from intent_engine import sweep as baseline


def run(root, output, cache):
    check(not output.exists() and not cache.exists(), "use a new output and cache")
    keys = verify(root)
    repair_lock(root)
    frozen = obj(root/"sealed.json")
    check(frozen == final_snapshot(root), "decision drift")
    check(obj(root/"results.json")["seal"] == sha((root/"sealed.json").read_bytes()), "grading")
    body = (root/"truth"/"manifest.json").read_bytes()
    check(sha(body) == obj(root/"freeze.json")["seal"], "label drift")
    manifest = json.loads(body)
    check(set(keys) == set(manifest["cases"]), "inventory")
    boards = {r["origin"]:r["board"] for r in manifest["cases"].values()}
    cache.mkdir(parents=True)
    rows = {}
    for origin, files in manifest["originals"].items():
        clean = b._seal_read(root/"truth"/"originals"/origin, files)
        facts, parts, _ = analyze(clean)
        items = sweep(facts, parts, set(), cache/"role")
        old = baseline(facts, parts, set(), cache/"control")
        roles = {r:role_spice.identify(facts,parts,r,p)["role"] for r,p in parts.items()}
        rows[boards[origin]] = dict(passives=len(parts), targets=len(b._targets(b._parse(clean))),
                                    examples=items, control=old, roles=roles)
    sims = [x for row in rows.values() for x in row["examples"]]
    totals = dict(parts=sum(r["passives"] for r in rows.values()),
                  targets=sum(r["targets"] for r in rows.values()),
                  boards=sum(bool(r["examples"]) for r in rows.values()),
                  found=len(sims), complete=sum(x["complete"] for x in sims),
                  bounded=sum(x["constrained"] and x["complete"] for x in sims),
                  violations=sum(x["violation"] for x in sims),
                  runs=sum(x["runs"] for x in sims), cache=sum(x["cacheHits"] for x in sims),
                  modes=dict(Counter(x["condition"]["mode"] for x in sims)))
    check(frozen == final_snapshot(root) and len(rows) == 12, "inventory drift")
    old = [x for row in rows.values() for x in row["control"]]
    totals["control"] = dict(found=len(old), complete=sum(x["complete"] for x in old),
                  boards=sum(bool(r["control"]) for r in rows.values()),
                  bounded=sum(x["constrained"] and x["complete"] for x in old),
                  modes=dict(Counter(x["condition"]["mode"] for x in old)))
    totals["roles"] = dict(Counter(v for b in rows.values() for v in b["roles"].values()))
    save(output, dict(seal=sha((root/"sealed.json").read_bytes()), totals=totals, boards=rows))
    print(totals)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("output",type=Path)
    cli.add_argument("cache",type=Path)
    ns = cli.parse_args()
    run(ns.root,ns.output,ns.cache)
