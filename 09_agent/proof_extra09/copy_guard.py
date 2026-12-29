"""Default copy-only entry. All reference comparisons live outside this module."""
import argparse
from pathlib import Path
from xml.etree import ElementTree as xml
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent/"proof09")]
from proof_repair import (read, stamp, sha, obj, check, save, gate, audit, load, normalize,
                          population, conserved, prepare, untouched)
from advance09.assembly import placement
from verified_marking import resolve


def registered(event, pair, sides, ref, item):
    """Re-register with the new component excluded as a supporting anchor."""
    try:
        geometry = event["geometry"]
        pins = geometry["sheetEvidence"]
        if (not geometry["strict"] or geometry["ref"] != ref or geometry["orientations"] != 1
                or not geometry["usedPlacement"] or not pins["calibrated"]
                or not event["registration"]["strong"] or not item["q"]):
            return False
        # The proposed value can have a different literal unit (47n vs 47000p).
        # Remove the target entirely before fitting, then verify its physical pose separately.
        masked = {}
        for ext, group, tag in (("brd","elements","element"), ("sch","parts","part")):
            tree = xml.fromstring(pair[ext])
            parent, = tree.findall(".//"+group)
            node, = [p for p in parent.findall(tag) if p.get("name") == ref]
            parent.remove(node)
            masked[ext] = xml.tostring(tree,encoding="utf-8")
        evidence = placement.register(sides, masked)[ref]
        if not evidence["strong"] or evidence != event["registration"] or not evidence["transform"] or evidence["localConflict"]:
            return False
        ele = placement.prior._indexed(pair["brd"], ".//elements/element")[ref]
        return (evidence["q"] == item["q"] and evidence["package"] == ele.get("package") and
                evidence["anchors"] >= max(3, 4*evidence["conflicts"]) and
                placement._consistent(evidence, placement._actual(ele), (0.,0.,0.)))
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, ArithmeticError):
        return False


def hold(plan, before, after, raw, sides, anchor):
    """The input is a live plan or a sealed candidate with matching checkpoints."""
    check(plan["input"] == stamp(before) and plan["files"] == stamp(after)
          and plan["placements"] == stamp(sides) and plan["assembly"] == sha(raw), "binding changed")
    edits = plan["edits"]
    denied = set(plan["reasons"])
    changed = {k.split(":",1)[1].partition(".")[0] for k in edits}
    removed, details = set(), {}
    if not edits:
        return dict(allow=False, holds=sorted(denied), lifted=[], evidence={})
    if denied - {"conflict","unknown","unreadable","pin disagreement"}:
        return dict(allow=False, holds=sorted(denied), lifted=[], evidence={})
    bill = load(raw)
    final = audit(after, bill)
    check(final == plan["final"], "new inspection disagrees")
    check(plan["preview"] and edits == [k for t in plan["journal"] if t["kept"] for k in t["actions"]],
          "different edit journal")
    if not conserved(before,after,edits) or not plan["conservation"]:
        denied.add("whole XML delta")
    if population(after,bill) or final["alerts"] or any(not t["kept"] for t in plan["journal"]):
        denied.add("residual or rollback")
    denied.update(untouched(after,final,bill,edits))
    lost = [k[5:] for k in edits if k.startswith("lost:")]
    if lost:
        stages = [t for t in plan["journal"] if "geometry" in t]
        if (len(stages) != 1 or len(lost) != 1 or
                not registered(stages[0], after, sides, lost[0], bill.get(lost[0]))):
            denied.add("unverified physical pose")
    if "pin disagreement" in denied:
        from contacts.hold_review import witnesses
        evidence = witnesses(after)
        if (evidence and set(evidence) == set(final["bad"]) and not changed.intersection(evidence)
                and evidence == witnesses(anchor)):
            removed.add("pin disagreement")
            details["independentContacts"] = len(evidence)
    special = {"conflict","unknown","unreadable"} & denied
    if special:
        remaining, proof = resolve(after,raw,bill,final,changed)
        removed.update(special - remaining)
        details["passives"] = proof
    blocked = denied - removed
    return dict(allow=not blocked, holds=sorted(blocked), lifted=sorted(removed), evidence=details)


def decide(work, before, raw, sides, plan):
    anchor = before
    for stage in plan["journal"]:
        if not stage["kept"] or not all(s.startswith("open:") for s in stage["actions"]):
            break
        name = stage["stage"]
        check(name.startswith("contact-") and name[8:].isdigit(), "unexpected contact path")
        anchor = read(work/name)
        check(stamp(anchor) == stage["files"], "contact drift")
    after = read(work/"preview") if plan["preview"] else before
    return hold(plan, before, after, raw, sides, anchor), after


def review(source, assembly, output, binding, front=None, back=None):
    """No writes to the input. Do not use frozen experiment release folders here."""
    source = source.resolve(strict=True)
    check(not output.exists() and not output.resolve().is_relative_to(source), "new separate output required")
    before = read(source)
    sides = {k:p.read_bytes() for k,p in (("front",front),("back",back)) if p}
    data = assembly.read_bytes()
    index = obj(binding)
    check(index.get("revision") and index["files"] == stamp(before) and index["assembly"] == sha(data)
          and index.get("placements",{}) == stamp(sides), "wrong assembly")
    raw = normalize(data)
    output.mkdir()
    work = output/"review"
    plan = prepare(before, raw, sides, work, enhanced=True)
    save(work/"audit.json",plan)
    result, candidate = decide(work,before,raw,sides,plan)
    check(read(source) == before and assembly.read_bytes() == data and obj(binding) == index and
          all(p is None or p.read_bytes() == sides[k] for k,p in (("front",front),("back",back))),
          "source changed")
    if result["allow"]:
        gate.snapshot(output/"review-copy",candidate)
    status = dict(result, input=index, preview=plan["preview"], productionRelease=False)
    save(output/"decision.json",status)
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(allow_abbrev=False)
    for field in ("source","assembly","output","binding","--front","--back"):
        p.add_argument(field,type=Path)
    print(review(**vars(p.parse_args())))
