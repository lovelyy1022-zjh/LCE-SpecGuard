"""Post-hoc single-anchor experiment. Only permits a single GND return on a proven surface."""
import argparse
from role_fixture import (directory,native,load,save,need,read_copy,clone,checked,editor,COMMON,sha)
from dual_apply import REBUILD
from dual_refresh import REFLOW
from dual_audit import CAPTURE
from dual_grade import same_fault
from visible import project,decide
from plane_review import supports,check
from operate import safe_to_keep


def extension(job,view):
    need(view==load(job/"candidate/view.json"),"different input")
    need(decide(view)==dict(status="no_action",actions=[]),"baseline action exists")
    need(check(job)["status"]=="geometry_supported","inadequate placement evidence")
    spec,=supports(view)
    t=spec["template"]
    signal=spec["signalIndex"]
    nets={t["numbers"][signal]:spec["signal"],t["numbers"][1-signal]:spec["ground"]}
    action=dict(ref=spec["ref"],nets=nets,schematic=spec["schematic"],pcb=spec["pcb"],
                peer=t["ref"],part=t["part"],value=t["value"],footprint=t["footprint"],
                layer=t["layer"],evidence=dict(kind="grounded_divider",solidReturn=True))
    return dict(status="proposed",actions=[action])


def restore(job,trial,cli,source):
    path=clone(trial,source)
    verify=checked(path)
    need(verify["sha"]==sha(source),"invalid fault clone")
    with editor(cli,path) as call:
        state=call("restore_input",COMMON+"return await state();")
    same_fault(load(job/"confirmed.json"),state)
    need(extension(job,project(state))==load(trial/"decision.json"),"rollback inference")
    save(trial/"recovery.json",dict(state=state,file=checked(path),beforeOpen=verify["sha"],
                                     sessionsClosed=True))


def apply(job):
    trial=native.isolate(job/"extension")
    trial.mkdir()
    view=project(load(job/"confirmed.json"))
    decision=extension(job,view)
    save(trial/"view.json",view)
    save(trial/"decision.json",decision)
    write=decision["actions"]
    material=read_copy(job,load(job/"input.json"))
    path=clone(trial,material)
    cli=native.LcedaCli(tmp=trial/"cli")
    print("isolated hypothesis",flush=True)
    with editor(cli,path) as call:
        result=call("plane_attach",REBUILD,plan=write,whole=False)
    save(trial/"created.json",result)
    if not result.get("failure"):
        evidence=checked(path)
        path=clone(trial,read_copy(trial,evidence))
        print("separate repour",flush=True)
        with editor(cli,path) as call:
            final=call("plane_reflow",REFLOW,plan=write)
        final.update(prior=evidence,created=result["created"],placed=result["placed"])
    else:
        final=result
    save(trial/"edited.json",final)
    print("final reopen",flush=True)
    with editor(cli,path) as call:
        packet=call("plane_verify",COMMON+"const snapshot=await state();"
                    +"const physical=await(async()=>{"+CAPTURE+"})();return {snapshot,physical};",
                    refs=[p["ref"] for p in write] if final.get("placed") else [],baseline=False)
    reopened=packet["snapshot"]
    save(trial/"physical.json",packet["physical"])
    save(trial/"reopened.json",reopened)
    save(trial/"followup.json",decide(project(reopened)))
    save(trial/"write.json",dict(file=checked(path),inputHash=sha(material),sessionsClosed=True,submitted=1))
    need(material==read_copy(job,load(job/"input.json")),"input drift")
    kept=safe_to_keep(job,trial) and not final.get("failure")
    from plane_contact import verify_contact
    try:
        contact=verify_contact(job)
    except (ValueError,KeyError,IndexError,TypeError):
        contact=dict(passed=False)
    save(trial/"contact.json",contact)
    kept=kept and contact["passed"]
    save(trial/"policy.json",dict(kept=kept,outcome="staged" if kept else "rejected",release=False))
    # Scoring first sees the original only now. A failed comparison can retire
    # this test artefact but cannot inform the decision or trigger retuning.
    from role_grade import check_trial
    grade=check_trial(job,alternate=True)
    if not any(r["verified"] for r in grade["faults"]):
        print("reject and recover",flush=True)
        restore(job,trial,cli,material)
    print(check_trial(job,alternate=True),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("job")
    apply(directory(p.parse_args().job))
