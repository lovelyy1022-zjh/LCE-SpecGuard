"""Repair copies from bound manufacturing evidence. Never opens a reference pair."""
import argparse
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent/"iterate09"), str(HERE.parent)]
import iterate_repair as prior
from passport import check, read, save, obj, stamp, sha, gate, inventory
from proof09.evidence.evidence_proof import load, untouched, population
from proof09.proof_annotations import audit, independent
from proof09.proof_delta import conserved
from proof09.sources.partlist import normalize
from proof09.shape import shape_proof as engine
import staged_repair as previous
import guarded


def recover(folder, before, bill, ref):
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


def prepare(pair, raw, sides, folder, enhanced):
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
    cohort = dict(initial["population"])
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
            builder = rebuild if enhanced else prior.rebuild
            revised, event, attrs, cal = builder(folder, old, bill, sides, action[5:])
        else:
            revised, event = previous.modify(folder/("edit-%d" % index), old, {action: pending[action]})
        if event["kept"]:
            nxt = audit(revised, load(raw))
            signature = tuple(sorted(stamp(revised).items()))
            new_alerts = set(nxt["alerts"])-set(current["alerts"])
            if (signature in hashes or action in nxt["alerts"] or
                    any(s in new_alerts for s in attempted) or
                    not set(nxt["bad"]) <= set(current["bad"]) or
                    not set(nxt["population"]) <= set(current["population"]) or
                    (action.startswith("lost:") and action[5:] in nxt["population"])):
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
    delta = conserved(pair, state, edits)
    if not delta:
        reasons.add("unselected XML or invalid mapping")
    residual = population(state, load(raw))
    check(residual == final["population"], "population drift")
    if residual:
        reasons.add("unresolved population")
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
    reasons.update(untouched(state, final, load(raw), edits))
    if attrs == "semantic":
        reasons.add("unverified hidden text pose")
    if cal in {"ignored", "weak", "inconsistent"}:
        reasons.add("uncalibrated placement")
    if geometry.get("materialized") and any(s.startswith("lost:") for s in edits):
        reasons.update(guarded.unresolved(state, edits))
    if initial["implicit"] != final["implicit"]:
        reasons.add("changed power binding")
    if final["implicit"]:
        if any(s.startswith("lost:") for s in edits) and not independent(pair, state, final["implicit"], edits):
            reasons.add("power dispute on reconstruction")
        if edits and initial["implicit"] != audit(pair, load(raw))["implicit"]:
            reasons.add("new implicit witness")
    return dict(sites=sorted(seen), edits=edits, journal=journal, initial=initial, final=final,
                coverage=inventory(final), preview=bool(edits), offered=bool(edits), files=stamp(state),
                assembly=sha(raw), placements=stamp(sides), input=stamp(pair), reasons=sorted(reasons),
                iterations=decisions, simulation=attrs, calibration=cal,
                conservation=delta, originalPopulation=cohort, remainingPopulation=residual)


def export(folder, report, work, pair, raw):
    folder.mkdir()
    written = report["offered"] and not report["reasons"]
    if report["offered"]:
        saved = gate.snapshot(folder/"preview", read(work/"preview"))
        check(stamp(saved) == report["files"], "different preview")
        if written:
            copy = gate.snapshot(folder/"accepted", saved)
            check(copy == saved and audit(copy, load(raw)) == report["final"], "release drift")
            check(not population(copy, load(raw)) and conserved(pair, copy, report["edits"]), "unsafe delta")
    save(folder/"audit.json", dict(report, written=written))


def cycle(folder, pair, raw, sides, baseline=True):
    """A runs the exact old pipeline. B and C split only when a missing part is attempted."""
    original = raw
    raw = normalize(original)
    folder.mkdir()
    save(folder/"assembly.json", dict(source=sha(original), normalized=sha(raw)))
    if baseline:
        work = folder/"baseline"
        prior.cycle(work, pair, raw, sides, baseline=False)
        src = work/"C"
        old = obj(src/"audit.json")
        prior.export(folder/"A", src, old, set(old["reasons"]), raw)
    work = folder/"candidate"
    candidate = prepare(pair, raw, sides, work, enhanced=True)
    save(work/"audit.json", candidate)
    export(folder/"C", candidate, work, pair, raw)
    if baseline:
        if any("geometry" in e for e in candidate["journal"]):
            work = folder/"control"
            candidate = prepare(pair, raw, sides, work, enhanced=False)
            save(work/"audit.json", candidate)
        export(folder/"B", candidate, work, pair, raw)
    return confirm(folder, pair, original, sides, baseline)


def confirm(folder, pair, raw, sides, baseline=True):
    original = raw
    raw = normalize(original)
    check(obj(folder/"assembly.json") == dict(source=sha(original), normalized=sha(raw)), "assembly drift")
    seals = {}
    for arm in (("A","B","C") if baseline else ("C",)):
        path = folder/arm
        log = obj(path/"audit.json")
        if arm == "A":
            src = folder/"baseline"
            prior.confirm(src, pair, raw, sides, baseline=False)
            check(log == obj(src/"C"/"audit.json"), "baseline mismatch")
            work = src/"candidate"
        else:
            control = arm == "B" and any("geometry" in e for e in obj(folder/"candidate"/"audit.json")["journal"])
            work = folder/("control" if control else "candidate")
            plan = obj(work/"audit.json")
            check(log == dict(plan, written=bool(plan["offered"] and not plan["reasons"])), "decision drift")
        check(log["input"] == stamp(pair) and log["assembly"] == sha(raw)
              and log["placements"] == stamp(sides), "changed evidence")
        state, actions = pair, []
        for step in log["journal"]:
            if step["kept"]:
                stage = step["stage"]
                check(stage == "geometry" or (stage.startswith(("edit-", "contact-"))
                      and stage.split("-", 1)[1].isdigit()), "bad checkpoint")
                state = read(work/stage)
                actions.extend(step["actions"])
                check(stamp(state) == step["files"], "damaged checkpoint")
                if step.get("simulation"):
                    state = read(work/"simulation")
                    check(stamp(state) == step["simulation"], "damaged simulation checkpoint")
        check(actions == log["edits"] and stamp(state) == log["files"] and
              (not log["preview"] or read(work/"preview") == state), "preview drift")
        for name, present in (("accepted", log["written"]), ("preview", log["preview"])):
            dest = path/name
            check(dest.exists() == present and (not present or read(dest) == state), "changed outcome")
        if arm != "A" and log["written"]:
            check(log["conservation"] and conserved(pair, state, actions) and
                  not population(state, load(raw)), "invalid release")
        seals[arm] = sha((path/"audit.json").read_bytes().replace(b"\r\n", b"\n"))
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
