"""Use only reopened visible data to stage supported branches. Never promote to production."""
import argparse
from role_fixture import directory, native, load, save, need, read_copy, checked, clone, editor, COMMON
from operate import run, safe_to_keep, rollback
from visible import project, decide
from dual_grade import same_fault
from present_only import unique_gap, wire_contacts


def gaps(view):
    refs=set(view["symbols"]) & set(view["footprints"])
    return sorted(r for k in ("C","R") if (r:=unique_gap(refs,k)))


def execute(name):
    job=directory(name)
    trial=native.isolate(job/"candidate")
    submitted=run(job,trial)
    decision=load(trial/"decision.json")
    if not submitted:
        save(trial/"policy.json",dict(outcome="no_proposal",kept=False,release=False))
        return
    kept=(safe_to_keep(job,trial) and not load(trial/"edited.json").get("failure"))
    remaining=project(load(trial/"reopened.json"))
    if not kept:
        rollback(job,trial)
    need(decision==decide(load(trial/"view.json")),"inconsistent proposal")
    save(trial/"policy.json",dict(outcome="staged" if kept else "rejected",kept=kept,
                                  unresolvedNumbering=gaps(remaining),
                                  openWireContacts=len(wire_contacts(remaining)),release=False))
    print(name,"staged",kept,"numbering gaps",len(gaps(remaining)),flush=True)


def recovery_probe(name):
    """Reject the pre-refresh checkpoint, preserving an independent validated branch."""
    from dual_grade import checks
    job=directory(name)
    accepted=native.isolate(job/"candidate")
    need(load(accepted/"policy.json")["kept"] and safe_to_keep(job,accepted),"no protected branch")
    marker=load(accepted/"write.json")["file"]
    protected=read_copy(accepted,marker)
    unsuccessful=load(accepted/"created.json")["after"]
    need(checks(unsuccessful)[0]>checks(load(job/"confirmed.json"))[0],"no rejected write")
    read_copy(accepted,load(accepted/"edited.json")["prior"])
    trial=native.isolate(job/"rejected")
    trial.mkdir()
    save(trial/"decision.json",load(accepted/"decision.json"))
    rollback(job,trial)
    need(protected==read_copy(accepted,marker),"validated branch drift")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("jobs",nargs="+")
    p.add_argument("--recover-checkpoint",action="store_true")
    a=p.parse_args()
    for case in a.jobs:
        (recovery_probe if a.recover_checkpoint else execute)(case)
