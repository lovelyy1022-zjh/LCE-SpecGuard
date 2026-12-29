"""New linked pin interventions on the historical USB design, isolated EPRJ2 only."""
import sys
from native_trial import (
    init, OUT, native, source, need, new, editor, bridge, checked, read_copy, atomic,
    clone, load, seal, sha, choose, bind, align, READ, WRITE,
    stable, same_readback, checks,
)
from choose_nodes import choose as draw
from replay_capture import directory, prior, pair_samples
from replay_identity import verify
from loop_gate import project

KEY = "pins3"
WORK = OUT / "usb"


def interventions():
    """Combine two disjoint triplets if present, with no repair-result filtering."""
    with prior():
        desc = load(directory("qual_fresh3") / "read.json")
    used, chosen = set(), []
    for i in range(48):
        triple = draw(desc, "usb-iterate-v1/" + str(i))
        refs = {r for r, _, _, _ in triple}
        if refs & used:
            continue
        used.update(refs)
        chosen.extend(dict(ref=r, pin=p, old=a, new=b) for r, p, a, b in triple)
        if len(chosen) == 6:
            break
    need(len(chosen) == 6 and len(used) == 6, "no disjoint triplets")
    return desc["state"], chosen


def prepare():
    native.isolate(WORK).mkdir()
    data = source(KEY)
    baseline, errors = interventions()
    bind(baseline, errors)
    trial = WORK/"inject"
    cli, path = new(trial, data)
    atomic(trial, "fixture", dict(source=sha(data), operations=errors, script=seal(pair_samples.INJECT)))
    print("USB inject", len(errors), flush=True)
    with editor(cli, path) as call:
        trace = bridge(call, "new_pad_faults", pair_samples.INJECT, ops=errors)
        atomic(trial, "trace", trace)
    need(data == source(KEY), "archive modified")
    atomic(trial, "handle", checked(path))
    print("USB saved", checks(trace["original"]), checks(trace["missing"]), flush=True)


def checkpoint():
    trial = WORK/"inject"
    return read_copy(trial, load(trial/"handle.json"))


def run():
    # The scanner receives only this new damaged read, not the selected triplets.
    root = WORK/"resolve"
    data = checkpoint()
    cli, path = new(root, data)
    print("USB cold input", flush=True)
    with editor(cli, path) as call:
        start = bridge(call, "new_pad_scan", READ)
        ops = choose(start, False)
        need(ops and len(ops) <= 6, "outside automatic scope")
        bind(start, ops)
        atomic(root, "plan", dict(checkpoint=sha(data), state=start, ops=ops))
        print("USB apply", len(ops), flush=True)
        edit = bridge(call, "new_pad_restore", WRITE, batch=ops, dropLast=False)
        atomic(root, "edit", edit)
    saved = checked(path)
    atomic(root, "written", saved)
    print("USB verify fresh copy", flush=True)
    cold = clone(root, read_copy(root, saved))
    with editor(cli, cold) as call:
        final = bridge(call, "new_pad_verify", READ)
    atomic(root, "reopen", dict(handle=checked(cold), state=final))
    need(data == checkpoint(), "input drift")
    decision = assess(start, edit, final, ops)
    atomic(root, "result", decision)
    print("USB decision", decision["accepted"], checks(final), flush=True)


def assess(start, mutation, final, ops):
    try:
        need(ops == choose(start, False) and not choose(final, False), "residual proposal")
        verify(start, mutation["before"], mutation["after"], final, ops, False)
        accepted = True
    except ValueError:
        accepted = False
    return dict(accepted=accepted, seal=seal([start, mutation, final, ops]), release=False)


def audit():
    trial = WORK/"inject"
    work = WORK/"resolve"
    baseline, errors = interventions()
    source_digest = sha(source(KEY))
    need(load(trial/"fixture.json") == dict(source=source_digest, operations=errors,
                                           script=seal(pair_samples.INJECT)), "fixture drift")
    trace = load(trial/"trace.json")
    same_readback(baseline, trace["original"])
    wanted = baseline
    for action in errors:
        wanted = project(wanted, action, True)
    damaged, _ = align(baseline, trace["missing"], errors, warm=True)
    stable(wanted, damaged)
    plan = load(work/"plan.json")
    state, ops = plan["state"], plan["ops"]
    need(plan["checkpoint"] == sha(checkpoint()), "unbound review")
    same_readback(damaged, state)
    mark = load(work/"reopen.json")
    saved = read_copy(work, load(work/"written.json"))
    read_copy(work, mark["handle"])
    final = mark["state"]
    result = assess(state, load(work/"edit.json"), final, ops)
    need(result == load(work/"result.json"), "decision drift")
    need(len(ops) == len(errors) and all(dict(x, old=x["new"], new=x["old"]) in ops
                                        for x in errors), "unexpected correction")
    same_readback(baseline, final)
    return dict(project="USB", source=source_digest, checkpoint=sha(checkpoint()), saved=sha(saved),
                components=len(baseline["attrs"]), pads=len(baseline["pcb"]["pads"]),
                detected=len(ops), wrongNetwork=sum(bool(a["new"]) for a in errors),
                detached=sum(not a["new"] for a in errors), release=False,
                accepted=result["accepted"], exact=True, coldEquivalent=True,
                checks=[list(checks(s)) for s in (baseline, damaged, state, final)])


if __name__ == "__main__":
    init()
    if sys.argv[1:] == ["inject"]:
        prepare()
    elif sys.argv[1:] == ["run"]:
        run()
    elif sys.argv[1:] == ["audit"]:
        outcome = audit()
        if not (OUT/"usb.json").exists():
            atomic(OUT, "usb", outcome)
        need(load(OUT/"usb.json") == outcome, "USB summary drift")
        print(outcome)
    else:
        raise ValueError("expected inject, run or audit")
