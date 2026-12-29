"""Blind repair pipeline. Never opens a golden pair, historical variant, or score."""
import argparse
from pathlib import Path
from rail_audit import audit, load
from passport import check, read, save, obj, stamp, sha, gate, inventory, untouched
import staged_repair as previous
import guarded
import advance_repair as prior


def recover(folder, before, bill, ref):
    from iterate09.rebuild import joint as engine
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
        detail['pose'] = engine.pose_evidence(state, ref, bill[ref])
        revised, status = engine.restore(state, ref, bill[ref])
    except (ValueError, KeyError, TypeError, AttributeError):
        return state, entry, "invalid"
    if status == "semantic":
        saved = gate.snapshot(folder/"simulation", revised)
        check(engine.validate(state, saved, ref, bill[ref]), "simulation drift")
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
    """Fix one supported action at a time, reopening and replanning after each delta."""
    folder.mkdir()
    journal, seen, state = [], set(), pair
    # Treat connectivity as a precondition even for the very first BOM decision.
    opens = previous.contacts(pair)
    seen.update(opens)
    for i, key in enumerate(sorted(opens)):
        state, event = previous.modify(folder/("contact-%d" % i), state, {key: opens[key]})
        journal.append(event)
    bill = load(raw)
    initial = current = audit(state, bill)
    hashes = {tuple(sorted(stamp(state).items()))}
    decisions, attrs, cal = [], "none", "absent"
    attempted = set(opens)
    for index in range(12):
        seen.update(current["alerts"])
        missing = [k for k, r in current["rows"].items() if r["state"] == "missing"]
        pending = {**current["opens"], **current["values"]}
        action = next((s for s in sorted(pending, key=lambda x: (not x.startswith("open:"), x))
                       if s not in attempted), None)
        if not action and len(missing) == 1 and not current["rows"][missing[0]]["barriers"]:
            key = "lost:"+missing[0]
            if key not in attempted:
                action = key
        if not action:
            break
        attempted.add(action)
        old = state
        if action.startswith("lost:"):
            revised, event, attrs, cal = rebuild(folder, old, bill, sides, action[5:])
        else:
            revised, event = previous.modify(folder/("edit-%d" % index), old, {action: pending[action]})
        if event["kept"]:
            nxt = audit(revised, load(raw))
            signature = tuple(sorted(stamp(revised).items()))
            new_alerts = set(nxt["alerts"])-set(current["alerts"])
            if (signature in hashes or action in nxt["alerts"] or
                    any(s in new_alerts for s in attempted) or
                    not set(nxt["bad"]) <= set(current["bad"])):
                event.update(kept=False, failure="nonmonotone")
            else:
                current, state = nxt, revised
                hashes.add(signature)
        journal.append(event)
        decisions.append(dict(action=action, remaining=len(current["alerts"]), kept=event["kept"]))
    edits = [s for ev in journal if ev["kept"] for s in ev["actions"]]
    if edits:
        state = gate.snapshot(folder/"preview", state)
    final = audit(state, load(raw))
    check(final == current, "stale inspection")
    seen.update(final["alerts"])
    reasons = set(final["holds"])
    if final["alerts"]:
        reasons.add("unresolved findings")
    if not final["pins"] or not any(t["bom"] for t in final["rows"].values()):
        reasons.add("empty evidence")
    if any(not event["kept"] for event in journal):
        reasons.add("rollback")
    geometry = next((ev["geometry"] for ev in journal if "geometry" in ev), {})
    if geometry and not geometry.get("strict"):
        reasons.add("uncertified geometry")
    if attrs not in ("none", "semantic") or (geometry.get("metadataPreview") and attrs == "none"):
        reasons.add("unverified simulation option")
    reasons.update(untouched(state, final, bill, edits))
    if attrs == "semantic":
        reasons.add("unverified hidden text pose")
    if cal in {"ignored", "weak", "inconsistent"}:
        reasons.add("uncalibrated placement")
    if geometry.get("materialized") and any(s.startswith("lost:") for s in edits):
        reasons.update(guarded.unresolved(state, edits))
    if initial["implicit"] != final["implicit"]:
        reasons.add("changed power binding")
    if final["implicit"]:
        if any(s.startswith("lost:") for s in edits):
            reasons.add("power dispute on reconstruction")
        if edits and initial["implicit"] != audit(pair, load(raw))["implicit"]:
            reasons.add("new implicit witness")
    return dict(sites=sorted(seen), edits=edits, journal=journal, initial=initial, final=final,
                coverage=inventory(final), preview=bool(edits), offered=bool(edits), files=stamp(state),
                assembly=sha(raw), placements=stamp(sides), input=stamp(pair), reasons=sorted(reasons),
                iterations=decisions, simulation=attrs, calibration=cal)


def blocked(candidate):
    reasons = set(candidate["reasons"])
    if candidate["final"]["implicit"]:
        reasons.add("pin disagreement")
    return reasons


def cycle(folder, pair, raw, sides, baseline=True):
    folder.mkdir()
    if baseline:
        old = folder/"baseline"
        prior.cycle(old, pair, raw, sides, baseline=False)
        log = obj(old/"C"/"audit.json")
        export(folder/"A", old/"C", log, set(log["reasons"]), raw)
    work = folder/"candidate"
    candidate = prepare(pair, raw, sides, work)
    save(work/"audit.json", candidate)
    if baseline:
        export(folder/"B", work, candidate, blocked(candidate), raw)
    export(folder/"C", work, candidate, set(candidate["reasons"]), raw)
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
                check(audit(copy, load(raw)) == report["final"], "released inspection drift")
    save(path/"audit.json", dict(report, written=written, reasons=sorted(holds)))


def confirm(folder, pair, raw, sides, baseline=True):
    paths = ("A", "B", "C") if baseline else ("C",)
    seals = {}
    for key in paths:
        path = folder/key
        audit = obj(path/"audit.json")
        source = folder/("baseline" if key == "A" else "candidate")
        if key == "A":
            prior.confirm(source, pair, raw, sides, baseline=False)
            source = source/"C"
        before = obj(source/"audit.json")
        check(audit["input"] == stamp(pair) and audit["placements"] == stamp(sides)
              and audit["assembly"] == sha(raw), "changed evidence")
        expected = set(before["reasons"])
        if key == "B":
            expected = blocked(before)
        check(audit == dict(before, reasons=sorted(expected), written=bool(before["preview"] and not expected)),
              "decision drift")
        state = pair
        if key == "A":
            source = folder/"baseline"/"candidate"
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
