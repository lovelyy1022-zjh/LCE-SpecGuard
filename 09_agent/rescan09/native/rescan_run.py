"""Plan from reopened data before obtaining a write handle. Never release a design."""
import argparse
import re
from rescan_fixture import (native, load, save, directory, checked, read_copy, need, sha,
                            clone, editor, COMMON, MODIFY, zone)
from dual_apply import REBUILD
from dual_refresh import REFLOW
from dual_grade import checks, protect, same_fault
from dual_plan import own, tagged
from visible import project, decide
from rescan_solver import scan


def parts(state):
    rows=state["sch"]["netlist"]["rows"]
    result=[]
    for component in state["sch"]["components"]:
        ref=component.get("designator","")
        if not re.fullmatch(r"[RC][1-9]\d*",ref) or len(component["pins"])!=2:
            continue
        board=tagged(state["pcb"]["components"],ref)
        attrs=tagged(state["attrs"],ref)
        if board["footprint"]!=component["footprint"] or not attrs["uniqueId"] or (
                attrs["uniqueId"]!=component["uniqueId"]):
            continue
        pads=own(state["pcb"],board)
        nets={str(x["pinNumber"]):x.get("net") for x in rows if x["designator"]==ref}
        if len(pads)!=2 or len(nets)!=2 or len({str(p["padNumber"]) for p in pads})!=2:
            continue
        info=component.get("otherProperty") or {}
        result.append(dict(ref=ref,part=component["componentName"],symbol=component["value"],
                           land=attrs["value"],desc=info.get("Description") or "",
                           catalogue=info.get("LCSC Part Name") or "",
                           pins=sorted([[str(p["padNumber"]),nets.get(str(p["padNumber"])),
                                         p.get("net")] for p in pads])))
    return sorted(result,key=lambda p:p["ref"])


def diagnose(state):
    view=project(state)
    report=scan(view,parts(state))
    correction=decide(view)
    lost=report["missing"]
    actions=correction["actions"] if (
        lost["review"] and not lost["array"] and
        sorted(x["ref"] for x in correction["actions"])==lost["hints"]) else []
    return dict(**report,actions=actions)


def active(report):
    return bool(report["opens"] or report["wrong"] or report["missing"]["review"])


def targets(report):
    selected=[r["ref"] for field in ("wrong","opens","actions") for r in report[field]]
    need(all(len(report[k])<=1 for k in ("wrong","opens","actions")) and
         len(selected)==len(set(selected)),"ambiguous scope")
    return set(selected)


def acceptable(before,state,report):
    try:
        protect(before,state,targets(report))
        need(all(x<=y for x,y in zip(checks(state),checks(before))),"native regression")
        for item in report["wrong"]:
            need(tagged(state["sch"]["components"],item["ref"])["value"]==
                 tagged(state["attrs"],item["ref"])["value"]==item["new"],"stale value")
        for item in report["opens"]:
            pads=own(state["pcb"],tagged(state["pcb"]["components"],item["ref"]))
            need([p["net"] for p in pads if str(p["padNumber"])==item["pin"]]==[item["new"]],
                 "broken pad")
        for item in report["actions"]:
            ref=item["ref"]
            sym=tagged(state["sch"]["components"],ref)
            attr=tagged(state["attrs"],ref)
            body=tagged(state["pcb"]["components"],ref)
            pads=own(state["pcb"],body)
            need(sym["componentName"]==item["part"] and sym["value"]==attr["value"]==item["value"]
                 and sym["uniqueId"]==attr["uniqueId"] and sym["uniqueId"]
                 and body["footprint"]==sym["footprint"]==item["footprint"]
                 and {str(p["padNumber"]):p["net"] for p in pads}==item["nets"],
                 "rebuild mismatch")
        return not active(diagnose(state))
    except (KeyError,ValueError,TypeError):
        return False


WRITE = COMMON + MODIFY + "await alter(A.wrong,A.open);\n" + REBUILD[len(COMMON):]
PAIR = COMMON + MODIFY + r"""
await alter(A.wrong,A.open);
const fills=await fill();
return {created:[],placed:[],fills,after:await state()};
"""
need(REBUILD.startswith(COMMON),"changed editor bridge")


def run(name,probe=False,resume=False):
    job=directory(name)
    state=load(job/"confirmed.json")
    need(not (probe and resume),"incompatible experiments")
    trial=native.isolate(job/("continuation" if resume else ("probe" if probe else "candidate")))
    trial.mkdir()
    report=diagnose(state)
    save(trial/"plan.json",report)
    print(name,len(targets(report)),"actions",flush=True)
    incomplete=report["missing"]["review"] and not report["actions"]
    if probe:
        need(incomplete and report["wrong"] and report["opens"],"expected unsupported omission")
    if not targets(report) or (incomplete and not probe):
        save(trial/"outcome.json",dict(staged=False,rollback=False,release=False))
        return
    actions=report["actions"]
    source=read_copy(job,load(job/"input.json"))
    checkpoint=source
    if resume:
        prior=job/"candidate"
        record=load(prior/"write.json")
        need(load(prior/"outcome.json")["rollback"] and record["sessionsClosed"] and
             record["inputHash"]==sha(source) and load(prior/"plan.json")==report,
             "unproven prior attempt")
        same_fault(state,load(prior/"restore.json")["state"])
        interim=load(prior/"reopened.json")
        protect(state,interim,targets(report)-{a["ref"] for a in actions})
        residual=diagnose(interim)
        need(actions and not residual["wrong"] and not residual["opens"] and
             residual["actions"]==actions and residual["missing"]["review"] and
             residual==load(prior/"residual.json"),"unsafe checkpoint")
        checkpoint=read_copy(prior,record["file"])
        save(trial/"checkpoint.json",dict(source=record["file"],remaining=residual))
    path=clone(trial,checkpoint)
    cli=native.LcedaCli(tmp=trial/"cli")
    with editor(cli,path) as call:
        if resume:
            created=call("resume_omission",REBUILD,plan=actions,whole=False)
        else:
            created=call("solve_joint",WRITE if actions else PAIR,plan=actions,whole=False,
                         wrong=next(iter(report["wrong"]),None),open=next(iter(report["opens"]),None))
    save(trial/"created.json",created)
    first=checked(path)
    if actions and not created.get("failure"):
        print(name,"repour",flush=True)
        path=clone(trial,read_copy(trial,first))
        with editor(cli,path) as call:
            edited=call("repour",REFLOW,plan=actions)
    else:
        edited=created
    save(trial/"edited.json",edited)
    print(name,"reopen",flush=True)
    with editor(cli,path) as call:
        final=call("readback",COMMON+"return await state();")
    save(trial/"reopened.json",final)
    followup=diagnose(final)
    save(trial/"residual.json",followup)
    file=checked(path)
    need(source==read_copy(job,load(job/"input.json")),"input drift")
    gate=all(acceptable(state,s,report) for s in [edited["after"],final])
    good=(not probe and not created.get("failure") and not edited.get("failure") and gate)
    save(trial/"write.json",dict(first=first if edited is not created else None,
         file=file,inputHash=sha(source),sessionsClosed=True,probe=probe))
    print(name,"candidate",good,"residual",active(followup),"checks",checks(final),flush=True)
    if not good:
        print(name,"discard",flush=True)
        recovery=clone(trial,source)
        need(checked(recovery)["sha"]==sha(source),"bad rollback clone")
        with editor(cli,recovery) as call:
            rollback=call("restore_copy",COMMON+"return await state();")
        same_fault(state,rollback)
        need(diagnose(rollback)==report and file==checked(path),"recovery drift")
        save(trial/"restore.json",dict(state=rollback,file=checked(recovery),
             sourceHash=sha(source),sessionsClosed=True))
    save(trial/"outcome.json",dict(staged=good,rollback=not good,release=False))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("names",nargs="+")
    p.add_argument("--probe",action="store_true",help="exercise a rejected partial repair on a clone")
    p.add_argument("--resume",action="store_true",help="try the unresolved omission in a fresh clone")
    args=p.parse_args()
    with zone():
        for item in args.names:
            run(item,args.probe,args.resume)
