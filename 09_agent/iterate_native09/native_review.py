"""Staged native repair. Inspect actual editor states, not the injected actions."""
import sys
from native_trial import (
    init, need, expected_state, reverse, atomic, sha, clone, editor, checked,
    bridge, READ, WRITE, bom, OUT, read_copy, load, new, choose, bind,
    stable, same_readback, align, checks, seal, native,
)


def decisions(state):
    pins = choose(state, False)
    values = choose(state, True)
    need(pins and values and len(pins)+len(values) <= 6, "unsupported joint correction")
    need(not {p["ref"] for p in pins} & {v["ref"] for v in values}, "overlap")
    bind(state, pins+values)
    return dict(pins=pins, values=values)


def verify(start, plan, pin_edit, value_edit, cold):
    pins, values = plan["pins"], plan["values"]
    ops = pins + values
    need(plan == decisions(start), "proposal changed")
    states = []
    for raw in (pin_edit["before"], pin_edit["after"], value_edit["before"], value_edit["after"]):
        states.append(align(start, raw, ops, warm=True)[0])
    before, staged, next_input, edited = states
    same_readback(start, before)
    stable(expected_state(start, pins), staged)
    reverse(staged, pins)
    same_readback(staged, next_input)
    need(not choose(staged, False) and choose(staged, True) == values, "unrelated change")
    stable(bom.expected(next_input, values), edited)
    final, aliases = align(start, cold, ops, warm=False)
    need(not aliases, "persistent alias")
    same_readback(edited, final)
    reverse(final, pins)
    need(not choose(final, False) and not choose(final, True), "residual")
    need(all(a <= b for a, b in zip(checks(final), checks(start))), "new issues")


def checkpoint():
    root = OUT/"mixed"
    return read_copy(root, load(root/"damaged.json"))


def run(short):
    job = OUT/("omission" if short else "full")
    data = checkpoint()
    cli, path = new(job, data)
    print(job.name, "open verified copy", flush=True)
    with editor(cli, path) as call:
        start = bridge(call, "read_mixed", READ)
        plan = decisions(start)
        atomic(job, "plan", dict(input=sha(data), state=start, actions=plan))
        print(job.name, "pins", len(plan["pins"]), flush=True)
        pins = bridge(call, "restore_pins", WRITE, batch=plan["pins"], dropLast=False)
        atomic(job, "pins", pins)
        post = align(start, pins["after"], plan["pins"], warm=True)[0]
        stable(expected_state(start, plan["pins"]), post)
        reverse(post, plan["pins"])
        remaining = choose(post, True)
        need(remaining == plan["values"] and not choose(post, False), "unrelated drift")
        batch = remaining[:-1] if short else remaining
        need(batch, "missing second stage")
        print(job.name, "values", len(batch), flush=True)
        vals = bridge(call, "restore_values", bom.BATCH, mod=batch)
        atomic(job, "values", vals)
    receipt = checked(path)
    atomic(job, "write", receipt)
    reread = clone(job, read_copy(job, receipt))
    print(job.name, "cold read", flush=True)
    with editor(cli, reread) as call:
        cold = bridge(call, "open_fresh", READ)
    atomic(job, "reopen", dict(copy=checked(reread), state=cold))
    need(checkpoint() == data, "damaged input changed")
    if short:
        pending = choose(cold, True)
        need(pending == remaining[-1:] and not choose(cold, False), "uncontrolled fault")
        same_readback(align(start, vals["after"], plan["values"], warm=True)[0], cold)
        stable(bom.expected(post, batch), cold)
    try:
        verify(start, plan, pins, vals, cold)
        accepted = True
    except ValueError:
        accepted = False
    need(accepted != short, "unexpected release decision")
    atomic(job, "result", dict(source=sha(data), accepted=accepted, production=False,
                              evidence=seal([start, plan, pins, vals, cold])))
    print(job.name, "accepted", accepted, "checks", checks(start), checks(cold), flush=True)


if __name__ == "__main__":
    init()
    need(sys.argv[1:] in (["full"], ["omission"]), "mode")
    run(sys.argv[1] == "omission")
