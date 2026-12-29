"""Real copy-only fault probe: a valid but unselected neighbouring repair must veto the file.

The probe sends only authorized test corrections to a disposable copy. Its
mock actuator deliberately writes a larger scope than the verifier approved.
Recovery always starts from the unchanged, archived damaged EPRJ2.
"""
import sys
from native_trial import (
    OUT, init, need, atomic, new, clone, checked, read_copy, load, bridge,
    READ, WRITE, editor, archive, sha, choose, bind, seal, stable,
    same_readback, expected_state, reverse, checks, align, compare,
)
from pair_policy import inspect, authorize
from replay_identity import verify
from replay_audit import reference

SOURCE = "pins1"


def plan(state, probe):
    full = choose(state, False)
    scopes = inspect(state)
    need(len(scopes["ready"]) == 2 and not scopes["held"] and not scopes["objections"],
         "two independent groups required")
    subset = scopes["ready"][0] if probe else full
    for batch in (full, subset):
        bind(state, batch)
        need(authorize(scopes, batch, seal(scopes)) == "allowed", "invalid test correction")
    need((len(subset) < len(full)) == probe, "probe boundary")
    return dict(selected=subset, actuator=full)


def decide(state, transaction, edit, observed):
    selected = transaction["selected"]
    compare(state, edit["before"], selected, warm=True)
    intended = expected_state(state, selected)
    pos, _ = align(state, edit["after"], selected, warm=True)
    cold, _ = align(state, observed, selected, warm=False)
    same_readback(pos, cold)
    try:
        stable(intended, cold)
    except ValueError:
        return "reject-delta"
    reverse(cold, selected)
    return "hold-residual" if choose(cold, False) else "pass-copy"


def execute(probe):
    root = OUT / ("overscope" if probe else "retry")
    data = archive(SOURCE)
    cli, file = new(root, data)
    print(root.name, "new file", flush=True)
    with editor(cli, file) as call:
        start = bridge(call, "read_scope", READ)
        transaction = plan(start, probe)
        if not probe:
            rejected = load(OUT/"overscope"/"decision.json")
            original = load(OUT/"overscope"/"proposal.json")
            need(rejected["outcome"] == "reject-delta" and rejected["checkpoint"] == sha(data),
                 "no prior failure to roll back")
            same_readback(original["state"], start)
            need(original["transaction"]["actuator"] == transaction["actuator"], "wrong restart")
        atomic(root, "proposal", dict(checkpoint=sha(data), state=start, transaction=transaction))
        print(root.name, "apply", len(transaction["actuator"]), "selected", len(transaction["selected"]), flush=True)
        edit = bridge(call, "test_scope", WRITE, batch=transaction["actuator"], dropLast=False)
        atomic(root, "edit", edit)
    saved = checked(file)
    atomic(root, "write", saved)
    duplicate = clone(root, read_copy(root, saved))
    print(root.name, "cold review", flush=True)
    with editor(cli, duplicate) as call:
        cold = bridge(call, "read_restart", READ)
    atomic(root, "cold", dict(state=cold, handle=checked(duplicate)))
    need(archive(SOURCE) == data, "checkpoint altered")
    outcome = decide(start, transaction, edit, cold)
    atomic(root, "decision", dict(outcome=outcome, productionRelease=False, checkpoint=sha(data),
                                   evidence=seal([start, transaction, edit, cold])))
    print(root.name, outcome, checks(start), checks(cold), flush=True)
    need(outcome == ("reject-delta" if probe else "pass-copy"), "scope failure")


def audit(probe):
    root = OUT / ("overscope" if probe else "retry")
    receipt = load(root/"decision.json")
    proposal, edit, reopened = (load(root/(k+".json")) for k in ("proposal", "edit", "cold"))
    start, txn, cold = proposal["state"], proposal["transaction"], reopened["state"]
    saved = read_copy(root, load(root/"write.json"))
    read_copy(root, reopened["handle"])
    need(txn == plan(start, probe), "proposal mismatch")
    outcome = decide(start, txn, edit, cold)
    need(receipt == dict(outcome=outcome, productionRelease=False, checkpoint=sha(archive(SOURCE)),
                         evidence=seal([start, txn, edit, cold])), "decision drift")
    need(receipt["checkpoint"] == proposal["checkpoint"], "rollback mismatch")
    need(outcome == ("reject-delta" if probe else "pass-copy"), "unexpected outcome")
    clean, mutations, damaged = reference(SOURCE)
    stable(damaged, start)
    same_readback(clean, cold)
    full = txn["actuator"]
    need(len(full) == len(mutations) and all(
        dict(a, old=a["new"], new=a["old"]) in full for a in mutations), "unexpected writes")
    # This proof concerns actual actuator scope. The probe remains vetoed.
    proof = verify(start, edit["before"], edit["after"], cold, full, False)
    if not probe:
        old = load(OUT/"overscope"/"proposal.json")
        same_readback(old["state"], start)
        need(old["checkpoint"] == receipt["checkpoint"], "recovery not from original")
    return dict(phase=root.name, source=SOURCE, selected=len(txn["selected"]), writes=len(full),
                outcome=outcome, checkpoint=receipt["checkpoint"], saved=sha(saved),
                identity=proof, productionRelease=False, controls=[list(checks(s)) for s in (clean,start,cold)])


if __name__ == "__main__":
    init()
    if sys.argv[1:] == ["run"]:
        execute(True)
        execute(False)
    elif sys.argv[1:] == ["audit"]:
        result = [audit(True), audit(False)]
        if not (OUT/"scope.json").exists():
            atomic(OUT, "scope", result)
        need(result == load(OUT/"scope.json"), "scope receipt")
        print(result)
    else:
        raise ValueError("expected run or audit")
