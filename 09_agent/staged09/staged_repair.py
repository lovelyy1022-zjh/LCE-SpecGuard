"""Two-pass circuit repair. All writes are exclusive creations under a fresh destination."""
from pathlib import Path
from position_scan import anchors, read, check, sha, scan, inventory, save, obj
from nominal_inputs import analyze
from joint_scan import gate
from field_facts import structural
from staged09.production.bom import load


def stamp(pair):
    return {ext: sha(raw) for ext, raw in pair.items()}


def contacts(data):
    _, parts, _ = analyze(data)
    return {k: v for k, v in structural(parts).items() if k.startswith("open:") and v}


def attempt(path, state, actions, writer, validator):
    """Never update an earlier checkpoint. Invalid attempts have no release path."""
    try:
        result = writer()
        check(result is not None and result != state, "empty repair")
        after = gate.snapshot(path, result)
        check(validator(state, after, actions), "delta verification failed")
        return after, dict(stage=path.name, actions=sorted(actions), files=stamp(after), kept=True)
    except (ValueError, KeyError, TypeError, ArithmeticError, StopIteration, IndexError, AttributeError) as exc:
        return state, dict(stage=path.name, actions=sorted(actions), kept=False, failure=type(exc).__name__)


def validate_local(before, after, actions):
    """Undo exactly the selected attributes/contactrefs, then compare *every* XML node."""
    from xml.etree.ElementTree import tostring
    from position_scan import numeric
    prior = anchors.parse_pair(before)
    newer = anchors.parse_pair(after)
    check(actions and gate.serial(newer) == after, "noncanonical output")
    # Recover the electrical mapping from the *input*, never the intended output.
    _, _, _, wanted, actual, _ = anchors.connectivity(anchors.electrical_data(prior))
    for site, value in actions.items():
        tag, key = site.split(":", 1)
        ref, _, pad = key.partition(".")
        if tag == "open":
            check(wanted.get((ref, pad)) == value and not actual.get((ref, pad)), "pad precondition")
            nets = newer["brd"].findall(".//signals/signal")
            (net, pin), = [(n, p) for n in nets for p in n.findall("contactref")
                           if p.get("element") == ref and p.get("pad") == pad]
            check(net.get("name") == value and pin.attrib == {"element": ref, "pad": pad}
                  and not list(pin) and not pin.text and not pin.tail, "unexpected contact")
            net.remove(pin)
            continue
        check(tag in ("value", "common") and not pad, "action")
        for ext, path in (("sch", ".//parts/part"), ("brd", ".//elements/element")):
            old, new = [[n for n in d[ext].findall(path) if n.get("name") == ref] for d in (prior, newer)]
            check(len(old) == len(new) == 1, "identity")
            v = new[0].get("value")
            check(v == value and numeric(v, ref[0]) is not None, "value postcondition")
            prev = old[0].get("value")
            if ext == "brd" or tag == "common":
                check(numeric(prev, ref[0]) not in (None, numeric(v, ref[0])), "no nominal change")
                new[0].set("value", prev)
    return all(tostring(prior[k]) == tostring(newer[k]) for k in prior)


def modify(path, data, changes):
    def writer():
        return gate.assemble(anchors.parse_pair(data), changes, None)
    return attempt(path, data, changes, writer, validate_local)


def reconstruct(path, state, bill, ref):
    from staged09.rebuild.bom_geometry import propose, verified as validate, undo
    details = {}

    def writer():
        after, info = propose(state, bill, ref)
        details.update(info)
        return after

    def legal(before, after, actions):
        return validate(before, after, bill, ref) and undo(before, after, bill, ref) == before

    data, log = attempt(path, state, ["lost:"+ref], writer, legal)
    log["geometry"] = details
    return data, log


def process(pair, raw, folder, reverse=False, extend=False, sides=None):
    folder.mkdir()
    state = pair
    journal, seen = [], set()
    # The staged path does not even parse the BOM until the contacts have been
    # restored, reopened and checked. The comparator uses the reverse order.
    for phase in (("values", "contacts") if reverse else ("contacts", "values")):
        if phase == "contacts":
            changes = contacts(state)
            seen.update(changes)
        else:
            bill = load(raw)
            initial = scan(state, bill)
            seen.update(initial["alerts"])
            changes = initial["values"]
        if changes:
            state, event = modify(folder/phase, state, changes)
            journal.append(event)
    pre = scan(state, bill) if journal else initial
    seen.update(pre["alerts"])
    if extend:
        missing = [r for r, item in pre["rows"].items() if item["state"] == "missing"]
        if len(missing) == 1 and not pre["rows"][missing[0]]["barriers"]:
            if sides:
                from staged09.production.placement import register
                try:
                    poses = register(sides, state)
                except (ValueError, ArithmeticError, KeyError):
                    poses = {missing[0]: {"strong": False}}
                for ref, placement in poses.items():
                    if ref in bill:
                        bill[ref]["placement"] = placement
            state, event = reconstruct(folder/"geometry", state, bill, missing[0])
            journal.append(event)
    edits = [s for entry in journal if entry["kept"] for s in entry["actions"]]
    preview = bool(edits)
    if preview:
        state = gate.snapshot(folder/"preview", state)
    final = scan(state, load(raw))
    seen.update(final["alerts"])
    reasons = set(final["holds"])
    if any(ev.get("geometry") and not ev["geometry"].get("strict") for ev in journal):
        reasons.add("weak geometry")
    if any(not ev["kept"] for ev in journal):
        reasons.add("failed transaction")
    if not final["pins"] or not any(r["bom"] for r in final["rows"].values()):
        reasons.add("empty evidence")
    if final["alerts"]:
        reasons.add("outstanding alarms")
    # Never retain the last good edit as a whole-board success after a later rollback.
    release = bool(preview and not reasons)
    if release:
        copy = gate.snapshot(folder/"accepted", state)
        check(stamp(copy) == stamp(state) and scan(copy, load(raw)) == final, "release drift")
    report = dict(sites=sorted(seen), edits=edits, journal=journal, initial=initial, final=final,
                  coverage=inventory(final), preview=preview, offered=preview, written=release,
                  reasons=sorted(reasons), files=stamp(state), input=stamp(pair), assembly=sha(raw), placements=stamp(sides or {}))
    save(folder/"audit.json", report)
    return report


def confirm(folder, pair, raw, sides=None):
    log = obj(folder/"audit.json")
    check(stamp(sides or {}) == log["placements"], "placement drift")
    check(stamp(pair) == log["input"] and sha(raw) == log["assembly"], "input drift")
    state = pair
    for step in log["journal"]:
        if step["kept"]:
            state = read(folder/step["stage"])
            check(stamp(state) == step["files"], "checkpoint drift")
    check(stamp(state) == log["files"], "last checkpoint mismatch")
    for output, flag in (("preview", "preview"), ("accepted", "written")):
        p = folder/output
        check(p.exists() == log[flag] and (not log[flag] or read(p) == state), "copy drift")
    check(log["written"] == bool(log["preview"] and not log["reasons"]), "vote drift")
    return log


def review(source, assembly, destination, expected, front=None, back=None):
    """Local CLI requires a trusted mapping of the input pair and its assembly revision."""
    source = source.resolve(strict=True)
    assembly = assembly.resolve(strict=True)
    check(not destination.exists() and not destination.resolve().is_relative_to(source),
          "choose an unused, separate destination")
    pair, raw = read(source), assembly.read_bytes()
    check(expected.get("revision") and expected["files"] == stamp(pair)
          and expected["assembly"] == sha(raw), "wrong board, revision or BOM")
    sides = {side: path.read_bytes() for side, path in (("front", front), ("back", back)) if path}
    check(expected.get("placements", {}) == stamp(sides), "wrong placement")
    process(pair, raw, destination, extend=True, sides=sides)
    check(read(source) == pair and assembly.read_bytes() == raw, "source drift")
    log = confirm(destination, pair, raw, sides)
    return dict(automaticProductionRelease=False, sandboxAccepted=log["written"],
                sites=log["sites"], edits=log["edits"], holds=log["reasons"], coverage=log["coverage"])


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(allow_abbrev=False)
    for name in ("source", "assembly", "destination", "binding"):
        p.add_argument(name, type=Path)
    for name in ("--front", "--back"):
        p.add_argument(name, type=Path)
    args = p.parse_args()
    print(review(args.source, args.assembly, args.destination, obj(args.binding), args.front, args.back))
