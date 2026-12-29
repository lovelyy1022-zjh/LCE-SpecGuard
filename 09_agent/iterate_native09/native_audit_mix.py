"""Independent review of the regenerated EPRJ2 copies. Use only after decisions."""
from pathlib import Path
import json
from native_trial import (
    OUT, init, need, load, read_copy, request, archive, source, supply, sha, seal, bom, checks,
    atomic, stable, same_readback, align, expected_state, native,
)
from replay_audit import reference
from loop_gate import project
from native_review import decisions, checkpoint, verify


def original():
    base, pins, _ = reference("pins4")
    start = bom.expected(base, bom.INJECT)
    root = OUT/"mixed"
    trace = load(root/"trace.json")
    js, params = request("pins4")
    need(load(root/"request.json") == dict(input=sha(archive("values")), source=sha(source("values")),
        assembly=sha(supply()), fixture=seal(params), code=seal(js)), "different sources")
    # ERC primitives can include the current value. Validate the structural
    # projection against the known edit, but compare ERC to the actual prior
    # cold read of the two-value input, not the pristine ERC payload.
    from replay_capture import OUT as previous
    old = native.OUT
    try:
        native.OUT = previous / "savedReplay"
        job = native.OUT / "values"
        need(read_copy(job, load(job/"input.json")) == archive("values"), "wrong saved input")
        recorded = load(job/"review"/"plan.json")["state"]
    finally:
        native.OUT = old
    stable(start, trace["original"])
    same_readback(recorded, trace["original"])
    expected = start
    for pin in pins:
        expected = project(expected, pin, True)
    aligned, _ = align(start, trace["missing"], pins, warm=True)
    stable(expected, aligned)
    return base, aligned, pins + bom.INJECT


def audit(stage):
    root = OUT/stage
    short = stage == "omission"
    record = load(root/"result.json")
    proposal = load(root/"plan.json")
    edit = [load(root/(item + ".json")) for item in ("pins", "values")]
    reopened = load(root/"reopen.json")
    written = read_copy(root, load(root/"write.json"))
    read_copy(root, reopened["copy"])
    damaged = checkpoint()
    start, plan, final = proposal["state"], proposal["actions"], reopened["state"]
    need(proposal["input"] == sha(damaged) and plan == decisions(start), "changed proposal")
    need(record == dict(source=sha(damaged), accepted=not short, production=False,
                        evidence=seal([start, plan, *edit, final])), "wrong outcome")
    base, injected, faults = original()
    same_readback(injected, start)
    ops = plan["pins"] + plan["values"]
    need(len(ops) == len(faults) and all(
        dict(a, old=a["new"], new=a["old"]) in ops for a in faults), "nonexact recovery")
    if short:
        leftover = plan["values"][-1]
        partial = bom.expected(expected_state(start, plan["pins"]), plan["values"][:-1])
        stable(partial, final)
        same_readback(base, bom.expected(final, [leftover]))
        try:
            verify(start, plan, *edit, final)
        except ValueError:
            pass
        else:
            raise ValueError("omission not blocked")
    else:
        verify(start, plan, *edit, final)
        same_readback(base, final)
    return dict(scope="native editor replay", case=stage, pins=len(plan["pins"]),
                values=len(plan["values"]), accepted=not short, untouched=True,
                components=len(base["attrs"]), pads=len(base["pcb"]["pads"]),
                checks=[list(checks(s)) for s in (base, start, edit[0]["after"], final)],
                checkpoint=sha(damaged), saved=sha(written), productionRelease=False)


if __name__ == "__main__":
    init()
    rows = [audit("full")]
    if (OUT/"omission"/"result.json").is_file():
        rows.append(audit("omission"))
        need(rows[0]["checkpoint"] == rows[1]["checkpoint"], "rollback drift")
    payload = dict(models=0, runs=rows)
    if not (OUT/"receipt.json").exists():
        atomic(OUT, "receipt", payload)
    need(payload == load(OUT/"receipt.json"), "receipt drift")
    print(json.dumps(payload))
