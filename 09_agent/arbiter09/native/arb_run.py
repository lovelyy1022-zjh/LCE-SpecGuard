"""Supervise disposable repair sessions. Restart only from independently rechecked commits."""
import argparse
import os
import subprocess
import sys

from arb_fixture import native_jobs,directory,need,load,COMMON,sha
from arb_journal import STAGES,anchor,seal,atomic,read,execute,inputs,validate
from dual_grade import same_fault
from rescan_run import diagnose


def restore(job,binding,source,state,reason,label="rollback"):
    marker,result,_=execute(job,label,seal(binding),source,COMMON+"return await state();")
    same_fault(state,result)
    need(diagnose(result)==binding["plan"] and marker["source"]==binding["source"],
         "restore comparison failed")
    return dict(action="restored",reason=reason,stable=True,release=False)


def gate(job,binding):
    actual,source,state=anchor(job)
    need(actual==binding,"unexpected source or snapshot")
    return source,state


def worker(name,pin,interrupt=None):
    with native_jobs():
        job=directory(name)
        binding=load(job/"anchor.json")
        need(seal(binding)==pin and binding["job"]==name,"wrong supervisor")
        source,state=gate(job,binding)
        previous=pin
        plan=binding["plan"]
        history={}
        try:
            for ix,stage in enumerate(STAGES):
                exists=(job/(stage+".json")).exists()
                if exists:
                    marker,result,data=read(job,stage,previous)
                    if (job/"restart.json").is_file():
                        restart=load(job/"restart.json")
                        if restart["phase"]==stage:
                            need(restart["checkpoint"]==seal(marker),"interrupted commit changed")
                else:
                    need(not any((job/(s+".json")).exists() for s in STAGES[ix+1:]),
                         "gapped history")
                    script,args=inputs(stage,history,plan)
                    marker,result,data=execute(job,stage,previous,source,script,**args)
                need(marker["source"]==sha(source),"checkpoint input drift")
                review=validate(stage,result,history,state,plan)
                history[stage]=result
                previous=seal(marker)
                source=data
                if stage=="reopen":
                    history["verdict"]=review
                    if review["decision"]=="hold":
                        raise ValueError("no supported placement")
                if stage=="final":
                    history["review"]=review
                if interrupt==stage and not exists:
                    # The editor has saved and closed. Terminate this worker before
                    # handing any in-memory state to a different process.
                    print(name,"planned stop",stage,flush=True)
                    os._exit(75)
            gate(job,binding)
            outcome=dict(action="staged",decision=history["verdict"]["decision"],
                         review=history["review"],tip=previous,release=False)
        except (ValueError,KeyError,TypeError,IndexError,OSError) as exc:
            source,state=gate(job,binding)
            code="unsupported" if str(exc)=="no supported placement" else "rejected"
            print(name,"reject",str(exc)[:90],flush=True)
            outcome=restore(job,binding,source,state,code)
        atomic(job,"outcome",outcome)
        print(name,outcome["action"],flush=True)


def supervise(name,interrupt="correct"):
    with native_jobs():
        job=directory(name)
        need(not (job/"outcome.json").exists(),"already finished")
        bound,_,_=anchor(job)
        if not (job/"anchor.json").exists():
            atomic(job,"anchor",bound)
        need(load(job/"anchor.json")==bound,"source changed")
        cmd=[sys.executable,"-B","-X","utf8",__file__,name,"--worker",seal(bound)]
        first=subprocess.run(cmd+(["--stop",interrupt] if interrupt else []),check=False)
        if first.returncode==75:
            need(interrupt and (job/(interrupt+".json")).is_file(),"no checkpoint")
            event=dict(phase=interrupt,exit=75,checkpoint=seal(load(job/(interrupt+".json"))))
            atomic(job,"restart",event)
            print(name,"automatic restart",flush=True)
            subprocess.run(cmd,check=True)
        else:
            first.check_returncode()
        gate(job,bound)
        need(not load(job/"outcome.json")["release"],"unexpected promotion")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("names",nargs="+")
    p.add_argument("--worker",help=argparse.SUPPRESS)
    p.add_argument("--stop",choices=STAGES[:-1])
    p.add_argument("--direct",action="store_true")
    args=p.parse_args()
    if args.worker:
        worker(args.names[0],args.worker,args.stop)
    else:
        for name in args.names:
            supervise(name,None if args.direct else (args.stop or "correct"))
