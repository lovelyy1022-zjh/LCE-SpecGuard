"""Recompute after each saved operation. Inputs exclude injection labels and original copies."""
import argparse
import os
import subprocess
import sys

from loop_inject import (loop,directory,need,load,read_copy,sha,native,COMMON,fixture,READ)
from loop_gate import scan,confirm,same_readback,objections
from arb_journal import atomic,read,execute,seal
from dual_grade import same_fault
from lce_specguard.cli_bridge import CliError


WRITE=COMMON+fixture.MODIFY+r"""
const before=await state();
await alter(null,A.action);
return {before,after:await state()};
"""


def anchor(job):
    data=read_copy(job,load(job/"input.json"))
    state=load(job/"confirmed.json")
    return dict(job=job.name,file=sha(data),snapshot=seal(state),plan=scan(state)),data,state


def seed(job,probe,isolated=False):
    need(not (probe and isolated),"conflicting trial modes")
    folder=native.isolate(job/("isolated" if isolated else ("probe" if probe else "main")))
    bound,data,state=anchor(job)
    bound["probe"]=probe
    if isolated:
        bound["objections"]=seal(objections(state,bound["plan"]))
    return folder,bound,data,state


def resume(job,probe,lock,isolated=False):
    folder,bound,source,start=seed(job,probe,isolated)
    need(seal(bound)==lock and load(folder/"bound.json")==bound,"stale input or plan")
    state=start
    head=lock
    data=source
    completed=[]
    current=bound["plan"]
    def step(label,script,**kwargs):
        nonlocal head,data
        print(job.name,folder.name,label,flush=True)
        if (folder/(label+".json")).exists():
            marker,row,output=read(folder,label,head)
        else:
            marker,row,output=execute(folder,label,head,data,script,**kwargs)
        need(marker["source"]==sha(data),"source drift")
        head=seal(marker)
        data=output
        return row

    reason=""
    initial=len(current["actions"])
    if initial>4 or not initial or (current["blocked"] and not isolated):
        atomic(folder,"result",dict(status="held",restarted=0,release=False))
        return
    if probe:
        need(initial>1,"probe needs another fault")
    try:
        while current["actions"] and not (probe and completed):
            action=current["actions"][0]
            number=len(completed)+1
            label="edit"+str(number)
            result=step(label,WRITE,action=action)
            same_readback(state,result["before"])
            current=confirm(state,result["after"],action)
            state=result["after"]
            if isolated:
                need(seal(objections(state,current))==bound["objections"],"changed objections")
            completed.append(label)
            restart=folder/("restart"+str(number)+".json")
            snapshot=dict(tip=head,remaining=seal(current),exit=75)
            if not restart.exists():
                # The editor session has closed and its result has been re-read.
                os._exit(75)
            need(load(restart)==snapshot,"incorrect restart marker")
        last=step("reopen",READ)
        same_readback(state,last)
        need(scan(last)==current,"residual changed on reopen")
        if isolated:
            need(seal(objections(last,current))==bound["objections"],"objection drift")
        need(not current["actions"] and (isolated or not current["blocked"]) and not probe,
             "residual")
        status="candidate"
    except (ValueError,KeyError,IndexError,TypeError,OSError,CliError) as exc:
        reason=str(exc) if str(exc) in ("residual","extra DRC/ERC","unselected device attrs",
                                       "fault reports changed","unselected pads") else "validation"
        print(job.name,"reject",type(exc).__name__,reason,flush=True)
        need(seed(job,probe,isolated)[1]==bound,"changed source")
        marker,restored,_=execute(folder,"rollback",lock,source,READ)
        need(marker["source"]==sha(source) and scan(restored)==bound["plan"],"rollback mismatch")
        same_fault(start,restored)
        status="restored"
    need(seed(job,probe,isolated)[1]==bound,"source changed")
    atomic(folder,"result",dict(status=status,restarted=len(list(folder.glob("restart*.json"))),
                                tip=head,release=False,reason=reason))
    print(job.name,folder.name,status,flush=True)


def supervise(name,probe=False,isolated=False):
    job=directory(name)
    folder,bound,_,_=seed(job,probe,isolated)
    folder.mkdir(exist_ok=True)
    need(not (folder/"result.json").exists(),"already finished")
    if not (folder/"bound.json").exists():
        atomic(folder,"bound",bound)
    need(load(folder/"bound.json")==bound,"unexpected input")
    token=seal(bound)
    cmd=[sys.executable,"-B","-X","utf8",__file__,name,"--worker",token]
    if isolated:
        cmd.append("--isolate")
    if probe:
        cmd.append("--probe")
    for _ in range(5):
        child=subprocess.run(cmd,check=False)
        if child.returncode!=75:
            child.check_returncode()
            need((folder/"result.json").exists(),"missing worker result")
            return
        index=1+len(list(folder.glob("restart*.json")))
        parent=token if index==1 else load(folder/f"restart{index-1}.json")["tip"]
        marker,row,_=read(folder,"edit"+str(index),parent)
        atomic(folder,"restart"+str(index),dict(tip=seal(marker),exit=75,
                                                 remaining=seal(scan(row["after"]))))
        print(job.name,"worker restarted",index,flush=True)
    raise ValueError("too many changes")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("name")
    p.add_argument("--worker",help=argparse.SUPPRESS)
    p.add_argument("--probe",action="store_true")
    p.add_argument("--isolate",action="store_true")
    a=p.parse_args()
    with loop():
        if a.worker:
            resume(directory(a.name),a.probe,a.worker,a.isolate)
        else:
            supervise(a.name,a.probe,a.isolate)
