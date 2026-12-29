"""Review a bound EAGLE copy. A ranked alternative never acquires approval."""
from pathlib import Path
import argparse
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"09_agent/proof_extra09"))
import copy_guard as guard
from proof_extra09.rebuild import ranked_land as engine


def review(source, assembly, output, binding, front=None, back=None):
    decision = guard.review(source, assembly, output, binding, front, back)
    summary = dict(decision, manualAlternative=False, productionRelease=False)
    if decision["allow"]:
        return summary
    work = output/"review"
    plan = guard.obj(work/"audit.json")
    original = current = guard.read(source)
    raw = guard.normalize(assembly.read_bytes())
    guard.check(guard.stamp(original) == plan["input"] and guard.sha(raw) == plan["assembly"],
                "changed drawings or evidence")
    edits = []
    for event in plan["journal"]:
        if "geometry" in event:
            ref = event["geometry"].get("ref")
            bill = guard.load(raw)
            if ref not in bill:
                break
            if "registration" in event:
                bill[ref]["placement"] = event["registration"]
            candidate, proof = engine.preview(current,bill,ref)
            guard.check(not proof["approved"], "manual preview only")
            if candidate:
                guard.check(engine.undo(current,candidate,bill,ref) == current and
                            guard.conserved(original,candidate,edits+["lost:"+ref]), "unapproved delta")
                saved = guard.gate.snapshot(output/"manual-only",candidate)
                guard.check(saved == candidate and not (output/"review-copy").exists(),
                            "alternative verification")
                summary["manualAlternative"] = True
            guard.save(output/"alternatives.json", proof)
            break
        if not event["kept"]:
            break
        current = guard.read(work/event["stage"])
        guard.check(guard.stamp(current) == event["files"], "checkpoint changed")
        edits.extend(event["actions"])
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(allow_abbrev=False)
    for field in ("source","assembly","output","binding","--front","--back"):
        parser.add_argument(field,type=Path)
    print(review(**vars(parser.parse_args())))
