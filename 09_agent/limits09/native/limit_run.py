"""A checkpointed local actuator. No reference design and no injection labels."""
import argparse
import os
import subprocess
import sys

from limit_fixture import (limits,directory,need,load,read_copy,sha,COMMON)
from limit_gate import inspect,check_pair,active
from arb_journal import (seal,execute,atomic,read,PROOF,PAIR,REBUILD,REFLOW)
from arb_gate import inspect as physical,arbitration
from dual_grade import same_fault
from limit_pin import PIN_COMMON,fixture

PIN_RESTORE=PIN_COMMON+fixture.MODIFY+"await alter(null,A.open);return {after:await state()};"
# Prime both documents in the editor process before a cross-document transaction.
WARM_PAIR=PAIR.replace("await alter(A.wrong,A.open);",
                       "await state();await alter(A.wrong,A.open);")
need(WARM_PAIR!=PAIR,"missing actuator")


def origin(job,pin_only=False):
    source=read_copy(job,load(job/"input.json"))
    state=load(job/"confirmed.json")
    bound=dict(name=job.name,digest=sha(source),snapshot=seal(state),pinOnly=pin_only,
               proposal=inspect(state,pin_only))
    return bound,source,state


def decision(report):
    if not report["wrong"] and not report["opens"]:
        return "no supported edit"
    if any(len(report[k])>1 for k in ("wrong","opens","actions")):
        return "ambiguous scope"
    refs=[rec["ref"] for k in ("wrong","opens","actions") for rec in report[k]]
    if len(refs)!=len(set(refs)):
        return "overlap"
    if report["missing"]["review"] and not report["actions"]:
        return "unexplained omission"
    return "eligible"


def attempt(job,pin,stop,probe,pin_only=False):
    bound,source,state=origin(job,pin_only)
    view=PIN_COMMON if pin_only else COMMON
    need(seal(bound)==pin and bound==load(job/"bound.json"),"stale input")
    plan=bound["proposal"]
    evaluation=decision(plan)
    if probe:
        need(evaluation=="unexplained omission","unnecessary probe")
    elif evaluation!="eligible":
        atomic(job,"result",dict(status="held",reason=evaluation,release=False))
        return
    head=pin
    current=source
    history=[]
    def step(label,script,**args):
        nonlocal head,current
        print(job.name,"verify",label,flush=True)
        if (job/(label+".json")).exists():
            marker,result,data=read(job,label,head)
        else:
            marker,result,data=execute(job,label,head,current,script,**args)
        need(marker["source"]==sha(current),"file lineage")
        if label=="correct" and (job/"restart.json").exists():
            need(load(job/"restart.json")["tip"]==seal(marker),"wrong recovery point")
        head=seal(marker)
        current=data
        history.append(label)
        return result

    try:
        pair=step("correct",PIN_RESTORE if pin_only else WARM_PAIR,
                  wrong=next(iter(plan["wrong"]),None),
                  open=next(iter(plan["opens"]),None))
        check_pair(state,pair["after"],plan,pin_only)
        if stop:
            os._exit(75)
        need_full=bool(plan["actions"])
        if need_full:
            snap=step("reopen",PROOF,refs=[],baseline=False)
        else:
            snap=step("reopen",view+"return {state:await state()};")
        same_fault(pair["after"],snap["state"])
        remaining=check_pair(state,snap["state"],plan,pin_only)
        if not need_full:
            need(not active(remaining) and not probe,"residual")
        else:
            ruling=arbitration(snap["state"],snap["physical"])
            actions=ruling["actions"]
            need(actions and actions==plan["actions"] and not probe,"unproved action")
            result=step("build",REBUILD,plan=actions,whole=False)
            need(not result.get("failure") and result["placed"]==result["created"]==
                 [r["ref"] for r in actions],"interrupted rebuild")
            repaired=step("repour",REFLOW,plan=actions)
            need(repaired["fills"]>0 and not repaired.get("failure"),"repour")
            final=step("final",PROOF,refs=[r["ref"] for r in actions],baseline=False)
            physical(snap["state"],snap["physical"],actions[0],final["state"],final["physical"])
            need(not active(inspect(final["state"])),"residual")
        status="candidate"
    except (ValueError,KeyError,IndexError,TypeError,OSError) as error:
        print("held",str(error)[:80],flush=True)
        need(origin(job,pin_only)[0]==bound,"do not restore changed source")
        mark,restored,_=execute(job,"rollback",pin,source,view+"return await state();")
        need(mark["source"]==sha(source) and inspect(restored,pin_only)==plan,"restoration")
        same_fault(state,restored)
        status="restored"
    need(origin(job,pin_only)[0]==bound,"input drift")
    atomic(job,"result",dict(status=status,reason=evaluation,release=False,steps=history,
                            tip=head,probe=probe))
    print(job.name,status,flush=True)


def supervise(name,probe,pin_only=False):
    job=directory(name)
    need(not (job/"result.json").exists(),"already complete")
    bound=origin(job,pin_only)[0]
    if not (job/"bound.json").exists():
        atomic(job,"bound",bound)
    need(load(job/"bound.json")==bound,"changed evidence")
    cmd=[sys.executable,"-B","-X","utf8",__file__,name,"--worker",seal(bound)]
    if pin_only:
        cmd.append("--pin")
    if probe:
        cmd.append("--probe")
    if not (job/"correct.json").exists():
        res=subprocess.run(cmd+["--stop"],check=False)
        if res.returncode!=75:
            res.check_returncode()
            return
        atomic(job,"restart",dict(exit=75,tip=seal(load(job/"correct.json"))))
        print(name,"resume",flush=True)
    subprocess.run(cmd,check=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("jobs",nargs="+")
    parser.add_argument("--worker",help=argparse.SUPPRESS)
    parser.add_argument("--stop",action="store_true",help=argparse.SUPPRESS)
    parser.add_argument("--probe",action="store_true")
    parser.add_argument("--pin",action="store_true")
    args=parser.parse_args()
    with limits():
        for name in args.jobs:
            if args.worker:
                attempt(directory(name),args.worker,args.stop,args.probe,args.pin)
            else:
                supervise(name,args.probe,args.pin)
