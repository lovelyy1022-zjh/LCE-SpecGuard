"""Offline development probes over prior native API observations. No editor invocation."""
from copy import deepcopy
import sys
from native_trial import (
    OUT, need, native, atomic, sha, source, supply, load, seal, stable,
    bind, expected_state, reverse, bom, align
)
from replay_capture import CASES, prior, directory
from choose_nodes import choose
from loop_gate import project
from pair_policy import inspect, authorize
from native_bom_scan import scan, parts

ROOT = OUT.parent / "objects"
CASES_USED = ("pins1", "pins3", "pins4")


def scenario(case, desc, index):
    """Draw only from real unlocked pads. Never choose by repair outcome."""
    salt = "independent-object-series-1/" + case + "/" + str(index)
    mutations = [dict(ref=r, pin=p, old=old, new=new) for r, p, old, new in choose(desc, salt)]
    values = []
    if case == "pins4":
        candidates = [r for r in bom.INJECT if r["ref"] not in {x["ref"] for x in mutations}]
        values = candidates[:1 + index % 2]
    return mutations, values


def infer(state, order):
    """The scanner receives only the working view and, when present, the true production list."""
    report = inspect(state)
    need(not report["held"] and not report["objections"], "ambiguous topology")
    fixes = [x for group in report["ready"] for x in group]
    if fixes:
        need(authorize(report, fixes, seal(report)) == "allowed", "stale plan")
    staged = expected_state(state, fixes)
    labels = scan(staged, order)["ops"] if order else []
    bind(state, fixes + labels)
    return fixes, labels


def replay(before, after, order):
    pins, labels = infer(before, order)
    planned = bom.expected(expected_state(before, pins), labels)
    clean, aliases = align(before, after, pins + labels, warm=False)
    need(not aliases, "identity drift")
    stable(planned, clean)
    reverse(clean, pins)
    need(infer(clean, order) == ([], []), "remaining evidence")


def suspect(before, after, order):
    try:
        replay(before, after, order)
    except ValueError:
        return True
    return False


def roundtrip(folder, key, obj, write):
    if write:
        atomic(folder, key, obj)
    readback = load(folder / (key + ".json"))
    need(readback == obj, "persisted view changed")
    return readback


def exercise(folder, start, defects, values, order, write):
    if write:
        folder.mkdir()
    damaged = bom.expected(start, values)
    for error in defects:
        damaged = project(damaged, error, True)
    before = roundtrip(folder, "input", damaged, write)
    pins, labels = infer(before, order)
    planned = roundtrip(folder, "proposal", dict(pins=pins, values=labels, input=seal(before)), write)
    need(pins and planned["input"] == seal(before), "unbound proposal")
    staged = expected_state(before, pins)
    candidate = bom.expected(staged, labels)
    selected = {x["ref"] for x in pins+labels}
    untouched = next(a["designator"] for a in before["attrs"] if a["designator"] not in selected and a["uniqueId"])
    # Test both a submitted but missing operation and an unrelated component change.
    partial = (bom.expected(staged, labels[:-1]) if labels else expected_state(before, pins[:-1]))
    corrupted = deepcopy(candidate)
    next(a for a in corrupted["attrs"] if a["designator"] == untouched)["value"] = "UNAUTHORIZED"
    for key, bad in (("partial", partial), ("unselected", corrupted)):
        trial = roundtrip(folder, key, bad, write)
        need(suspect(before, trial, order), "unsafe acceptance")
        # Recover from the untouched input, never by editing the failed candidate.
        checkpoint = roundtrip(folder, "input", before, False)
        need(infer(checkpoint, order) == (pins, labels), "rollback mismatch")
    actual = roundtrip(folder, "restored", candidate, write)
    replay(before, actual, order)
    # Only after the working-state decision compare to the known clean snapshot.
    stable(start, actual)
    actions = pins + labels
    need(len(actions) == len(defects)+len(values) and all(
        dict(x, old=x["new"], new=x["old"]) in actions for x in defects+values), "incorrect correction")
    return dict(input=seal(before), restored=seal(actual), pins=len(pins), values=len(labels),
                omissionRejected=True, unselectedRejected=True, checkpointStable=True)


def run(write=False):
    native.OUT = ROOT
    need(ROOT == ROOT.resolve(), "redirected root")
    if write:
        ROOT.mkdir(parents=True)
    results = {}
    for key in CASES_USED:
        with prior():
            desc = load(directory("qual_" + CASES[key]) / "read.json")
        baseline = desc["state"]
        order = parts(supply()) if key == "pins4" else None
        source_hash = sha(source(key))
        need(infer(baseline, order) == ([], []), "unmodified control alert")
        rows, used, sites = [], set(), set()
        for index in range(1, 25):
            defects, values = scenario(key, desc, index)
            fingerprint = seal([defects, values])
            if fingerprint in used:
                continue
            used.add(fingerprint)
            sites.update((a["ref"], a["pin"]) for a in defects)
            rows.append(exercise(ROOT / f"{key}_{index}", baseline, defects, values, order, write))
            if len(rows) == 5:
                break
        need(sha(source(key)) == source_hash and rows, "original changed")
        results[key] = dict(source=source_hash, snapshots=len(rows), distinctPins=len(sites),
                            devices=len(baseline["attrs"]), pads=len(baseline["pcb"]["pads"]),
                            untouchedBaseline=True, samples=rows)
        print(key, len(rows), len(sites), flush=True)
    return dict(scope="offline native object snapshots only", projects=results, nativeWrites=0,
                editorSessions=0, modelCalls=0, productionRelease=False)


if __name__ == "__main__":
    need(sys.argv[1:] in (["run"], ["verify"]), "expected run or verify")
    write = sys.argv[1] == "run"
    data = run(write)
    receipt = ROOT / "summary.json"
    if write:
        atomic(ROOT, "summary", data)
    need(load(receipt) == data, "receipt mismatch")
