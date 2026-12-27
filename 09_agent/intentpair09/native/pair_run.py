"""Copy-on-write native transaction replay. This module never reads the intact design."""
import argparse
import os
import subprocess
import sys

from pair_base import (paired,directory,read_copy,sha,need,load,COMMON,READ,fixture)
from pair_policy import (inspect,challenges,authorize,expected_state,confirm,reverse,location)
from loop_gate import same_readback,stable
from arb_journal import seal,atomic,execute,read
from lce_specguard.cli_bridge import CliError


# In the explicit failure experiment, stop the actuator before the last requested
# operation. The verifier is given the full approved group, not the shortened list.
WRITE=COMMON+fixture.MODIFY+r"""
const before=await state();
for(const [index,op] of A.batch.entries()){
 if(A.dropLast && index===A.batch.length-1)break;
 await alter(null,op);
}
return {before,after:await state()};
"""


def anchor(job,probe):
    data=read_copy(job,load(job/"input.json"))
    state=load(job/"confirmed.json")
    plan=inspect(state)
    need(len(plan["ready"])<=6,"excessive automatic scope")
    if probe:
        need(len(plan["ready"])>=2 and len(plan["ready"][1])>1,"not a valid omission test")
    root=dict(job=job.name,data=sha(data),state=seal(state),plan=plan,
              refusals=challenges(plan),probe=probe)
    return root,data,state


def stage(job,label,head,data,script,**args):
    if (job/(label+".json")).exists():
        marker,result,out=read(job,label,head)
    else:
        index="".join(c for c in label if c.isdecimal())
        need(index and not any((job/f"{kind}{index}.json").exists()
                               for kind in ("decision","restart")),"missing committed stage")
        marker,result,out=execute(job,label,head,data,script,**args)
    need(marker["source"]==sha(data),"wrong checkpoint input")
    return seal(marker),out,result


def persist(job,n,record):
    key=f"decision{n}"
    file=job/(key+".json")
    if not file.exists():
        atomic(job,key,record)
    need(load(file)==record,"changed admission record")
    restart=job/f"restart{n}.json"
    if not restart.exists():
        os._exit(75)
    need(load(restart)==dict(exit=75,decision=seal(record)),"stale restart")


def evaluate(job,probe,token):
    bound,data,state=anchor(job,probe)
    need(seal(bound)==token and load(job/"bound.json")==bound,"stale root")
    head=token
    done=[]
    rejected=False
    aborted=False
    i=0
    while True:
        plan=inspect(state)
        if not plan["ready"]:
            break
        batch=plan["ready"][0]
        need(authorize(plan,batch,seal(plan))=="allowed","unapproved group")
        need(not ({location(x) for x in batch}&{location(x) for x in done}),"reused target")
        i+=1
        need(i<=7,"unbounded replay")
        controlled=probe and len(done)>0 and not rejected
        parent=head
        attempt=opened=None
        failure=""
        try:
            attempt,trial,result=stage(job,f"apply{i}",head,data,WRITE,
                                       batch=batch,dropLast=controlled)
            same_readback(state,result["before"])
            opened,trial,observed=stage(job,f"cold{i}",attempt,trial,READ)
            same_readback(result["after"],observed)
            confirm(state,result["after"],batch)
            confirm(state,observed,batch)
            reverse(observed,done+batch)
        except (ValueError,KeyError,IndexError,TypeError,CliError,OSError) as exc:
            failure=type(exc).__name__
            print(job.name,"rejected group",i,failure,flush=True)
        if failure or controlled:
            # Restore from the tip immediately preceding this group. No first-input
            # recovery, no reliance on the rejected trial or on the original design.
            need(anchor(job,probe)[0]==bound,"root changed before restore")
            head,data,restored=stage(job,f"restore{i}",parent,data,READ)
            same_readback(state,restored)
            reverse(restored,done)
            need(inspect(restored)==plan,"lost residual after rollback")
            if controlled:
                need(failure=="ValueError" and opened,"missing negative-control evidence")
                stable(expected_state(state,batch[:-1]),observed)
                reverse(observed,done+batch[:-1])
                need(any(batch[-1] in g for g in inspect(observed)["ready"]),
                     "incomplete write not visible after reopening")
                rejected=True
            else:
                aborted=True
            state=restored
        else:
            done.extend(batch)
            state=observed
            data=trial
            head=opened
        record=dict(index=i,parent=parent,requested=batch,attempt=attempt,cold=opened,
                    accepted=not failure and not controlled,tip=head,reason=failure,
                    retained=done,remaining=inspect(state),snapshot=seal(state),source=sha(data))
        persist(job,i,record)
        if aborted:
            break
    remaining=inspect(state)
    need(anchor(job,probe)[0]==bound,"input changed")
    need(not probe or rejected or aborted,"negative control skipped")
    reverse(state,done)
    status="complete" if not (remaining["held"] or remaining["ready"] or remaining["objections"]) else (
           "partial" if done else "held")
    atomic(job,"result",dict(tip=head,decisions=i,status=status,accepted=len(done),
                             rejected=rejected,aborted=aborted,release=False))
    print(job.name,status,len(done),flush=True)


def supervise(name,probe=False):
    job=directory(name)
    need(not (job/"result.json").exists(),"finished")
    root=anchor(job,probe)[0]
    if not (job/"bound.json").exists():
        atomic(job,"bound",root)
    need(load(job/"bound.json")==root,"input changed")
    cmd=[sys.executable,"-B","-X","utf8",__file__,name,"--worker",seal(root)]
    if probe:
        cmd.append("--probe")
    for _ in range(8):
        proc=subprocess.run(cmd,check=False)
        if proc.returncode!=75:
            proc.check_returncode()
            need((job/"result.json").exists(),"missing final record")
            return
        i=1+len(list(job.glob("restart*.json")))
        rec=load(job/f"decision{i}.json")
        need(rec["index"]==i,"unexpected restart position")
        atomic(job,f"restart{i}",dict(exit=75,decision=seal(rec)))
        print(name,"cold restart",i,flush=True)
    raise ValueError("too many worker restarts")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("job")
    parser.add_argument("--probe",action="store_true")
    parser.add_argument("--worker",help=argparse.SUPPRESS)
    args=parser.parse_args()
    with paired():
        if args.worker:
            evaluate(directory(args.job),args.probe,args.worker)
        else:
            supervise(args.job,args.probe)
