"""Blind repair pipeline. Never opens a golden pair, historical variant, or score."""
import argparse
from pathlib import Path
from passport import check, read, save, obj, stamp, sha, gate, inspect, inventory, untouched
import staged_repair as previous
import guarded
import simulation


def recover(folder, before, bill, ref):
    from advance09.geometry import recover as engine
    detail = {}
    def build():
        candidate, info = engine.propose(before, bill, ref)
        detail.update(info)
        return candidate

    def verify(a, b, actions):
        return engine.undo(a, b, bill, ref) == a
    state, entry = previous.attempt(folder/"geometry", before, ["lost:"+ref], build, verify)
    entry["geometry"] = detail
    if not entry["kept"]:
        return state, entry, "not rebuilt"
    try:
        revised, status = simulation.restore(state, ref, bill[ref])
    except (ValueError, KeyError, TypeError, AttributeError):
        return state, entry, "invalid"
    if status == "semantic":
        saved = gate.snapshot(folder/"simulation", revised)
        check(simulation.validate(state, saved, ref, bill[ref]), "simulation drift")
        entry["simulation"] = stamp(saved)
        state = saved
    return state, entry, status


def rebuild(folder, state, bill, sides, ref):
    from advance09.assembly.placement import register
    cal, pose = "absent", None
    if sides:
        try:
            pose = register(sides, state).get(ref)
        except (ValueError, ArithmeticError, KeyError):
            pose = {"strong": False, "conflicts": 1}
        if pose:
            cal = "strong" if pose["strong"] else "weak"
            if pose["strong"] or pose.get("conflicts") or pose.get("localConflict"):
                bill[ref]["placement"] = pose
            elif pose.get("q") is not None and pose["q"] != bill[ref]["q"]:
                bill[ref]["placement"] = pose
                cal = "inconsistent"
            else:
                # No coordinate-based placement. Independently search both drawings.
                cal = "ignored"
    state, entry, attrs = recover(folder, state, bill, ref)
    if pose:
        entry["registration"] = pose
    return state, entry, attrs, cal


def prepare(pair, raw, sides, folder):
    from advance09.assembly import bom
    folder.mkdir()
    journal, seen, state = [], set(), pair
    opens = previous.contacts(state)
    seen.update(opens)
    if opens:
        state, log = previous.modify(folder/"contacts", state, opens)
        journal.append(log)
    bill = bom.load(raw)
    initial = inspect(state, bill)
    seen.update(initial["alerts"])
    changes = initial["values"]
    if changes:
        state, log = previous.modify(folder/"values", state, changes)
        journal.append(log)
    candidates = [r for r, row in initial["rows"].items() if row["state"] == "missing"]
    attrs, cal = "none", "absent"
    if len(candidates) == 1 and not initial["rows"][candidates[0]]["barriers"]:
        state, log, attrs, cal = rebuild(folder, state, bill, sides, candidates[0])
        journal.append(log)
    edits = [s for event in journal if event["kept"] for s in event["actions"]]
    if edits:
        state = gate.snapshot(folder/"preview", state)
    final = inspect(state, bom.load(raw))
    seen.update(final["alerts"])
    reasons = set(final["holds"])
    if final["alerts"]:
        reasons.add("unresolved findings")
    if not final["pins"] or not any(t["bom"] for t in final["rows"].values()):
        reasons.add("empty evidence")
    if any(not entry["kept"] for entry in journal):
        reasons.add("rollback")
    geometry = next((ev["geometry"] for ev in journal if "geometry" in ev), {})
    if candidates and not geometry.get("strict"):
        reasons.add("uncertified geometry")
    if attrs not in ("none", "semantic"):
        reasons.add("unverified simulation option")
    # The strict policy is a second vote on the very same candidate.
    extra = untouched(state, final, bill, edits)
    if attrs == "semantic":
        extra.add("unverified hidden text pose")
    if cal in {"ignored", "weak", "inconsistent"}:
        extra.add("uncalibrated placement")
    if geometry.get("materialized"):
        extra.update(guarded.unresolved(state, edits))
    return dict(sites=sorted(seen), edits=edits, journal=journal, initial=initial, final=final,
                coverage=inventory(final), preview=bool(edits), offered=bool(edits), files=stamp(state),
                assembly=sha(raw), placements=stamp(sides), input=stamp(pair), reasons=sorted(reasons),
                additional=sorted(extra), simulation=attrs, calibration=cal)


def cycle(folder, pair, raw, sides, baseline=True):
    folder.mkdir()
    if baseline:
        old = folder/"baseline"
        prior = previous.process(pair, raw, old, extend=True, sides=sides)
        baseline_reasons = set(prior["reasons"])
        if prior["written"]:
            baseline_reasons.update(guarded.unresolved(read(old/"accepted"), prior["edits"]))
        export(folder/"A", old, prior, baseline_reasons, raw)
    work = folder/"candidate"
    candidate = prepare(pair, raw, sides, work)
    save(work/"audit.json", candidate)
    reasons = set(candidate["reasons"])
    if baseline:
        export(folder/"B", work, candidate, reasons, raw)
    export(folder/"C", work, candidate, reasons | set(candidate["additional"]), raw)
    return confirm(folder, pair, raw, sides, baseline)


def export(path, work, report, holds, raw):
    path.mkdir()
    written = report["preview"] and not holds
    if report["preview"]:
        saved = gate.snapshot(path/"preview", read(work/"preview"))
        check(stamp(saved) == report["files"], "different preview")
        if written:
            copy = gate.snapshot(path/"accepted", saved)
            if path.name != "A":
                from advance09.assembly.bom import load
                check(inspect(copy, load(raw)) == report["final"], "released inspection drift")
    save(path/"audit.json", dict(report, written=written, reasons=sorted(holds)))


def confirm(folder, pair, raw, sides, baseline=True):
    paths = ("A", "B", "C") if baseline else ("C",)
    seals = {}
    for key in paths:
        path = folder/key
        audit = obj(path/"audit.json")
        source = folder/("baseline" if key == "A" else "candidate")
        before = obj(source/"audit.json")
        check(audit["input"] == stamp(pair) and audit["placements"] == stamp(sides)
              and audit["assembly"] == sha(raw), "changed evidence")
        expected = set(before["reasons"])
        if key == "A":
            previous.confirm(source, pair, raw, sides)
            if before["written"]:
                expected.update(guarded.unresolved(read(source/"accepted"), before["edits"]))
        elif key == "C":
            expected.update(before["additional"])
        check(audit == dict(before, reasons=sorted(expected), written=bool(before["preview"] and not expected)),
              "decision drift")
        state = pair
        for step in audit["journal"]:
            if step["kept"]:
                state = read(source/step["stage"])
                check(stamp(state) == step["files"], "damaged checkpoint")
                if step.get("simulation"):
                    state = read(source/"simulation")
                    check(stamp(state) == step["simulation"], "damaged simulation checkpoint")
        check(stamp(state) == audit["files"] and (not audit["preview"] or read(source/"preview") == state),
              "preview drift")
        for name, present in (("accepted", audit["written"]), ("preview", audit["preview"])):
            p = path/name
            check(p.exists() == present and (not present or read(p) == state), "changed outcome")
        seals[key] = sha((path/"audit.json").read_bytes().replace(b"\r\n", b"\n"))
    return seals


def review(source, assembly, output, binding, front=None, back=None):
    source = source.resolve(strict=True)
    check(not output.exists() and not output.resolve().is_relative_to(source), "new separate output required")
    pair, raw = read(source), assembly.read_bytes()
    sides = {k: p.read_bytes() for k, p in (("front", front), ("back", back)) if p}
    index = obj(binding)
    check(index.get("revision") and stamp(pair) == index["files"] and sha(raw) == index["assembly"]
          and stamp(sides) == index.get("placements", {}), "wrong input binding")
    cycle(output, pair, raw, sides, baseline=False)
    check(pair == read(source) and raw == assembly.read_bytes() and
          all(path is None or path.read_bytes() == sides[k] for k, path in (("front", front), ("back", back))),
          "source modified")
    report = obj(output/"C"/"audit.json")
    return dict(preview=report["preview"], acceptedCopy=report["written"], productionRelease=False,
                findings=report["sites"], holds=report["reasons"], edits=report["edits"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(allow_abbrev=False)
    for name in ("source", "assembly", "output", "binding", "--front", "--back"):
        parser.add_argument(name, type=Path)
    print(review(**vars(parser.parse_args())))
