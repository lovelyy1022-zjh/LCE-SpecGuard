"""Blind circuit scan with post-reopen verification, without ground-truth access."""
import json
from pathlib import Path
import subprocess
import sys
from native_worker import OUT,HERE,native,directory,need
from pair_base import READ,editor,clone,load,read_copy,sha,checked
from pair_run import WRITE
from pair_policy import inspect,authorize,confirm
from loop_gate import same_readback
from arb_journal import seal,atomic


def propose(state):
    plan=inspect(state)
    ops=[a for batch in plan["ready"] for a in batch]
    if ops:
        need(len(ops)<=6 and authorize(plan,ops,seal(plan))=="allowed","unexpected scope")
    return dict(plan=plan,ops=ops)


def worker(state):
    proc=subprocess.run([sys.executable,"-B","-X","utf8",__file__,"scan"],
                        input=json.dumps(state).encode(),capture_output=True,check=True)
    result=json.loads(proc.stdout)
    need(result==propose(state),"worker divergence")
    return result


def verify_repair(state,observed,ops):
    need(ops,"no supported action")
    remaining=confirm(state,observed,ops)
    return not (remaining["ready"] or remaining["held"] or remaining["objections"])


def decide(job,probe):
    # Read only an opaque handle to the damaged snapshot. Labels and original
    # project bytes are retained by the injector, outside the solver input.
    receipt=load(job/"blind.json")
    data=read_copy(job,receipt)
    parent=seal(receipt)
    n=0
    for truncated in ([True,False] if probe else [False]):
        n+=1
        base=job/f"retry{n}"
        base.mkdir()
        path=clone(base,data)
        cli=native.LcedaCli(tmp=base/"cli")
        print(job.name,n,"read",flush=True)
        with editor(cli,path) as call:
            state=call("inspect_only",READ)
            batch=worker(state)
            bound=dict(request=batch,input=seal(state),parent=parent,source=sha(data))
            atomic(base,"bound",bound)
            ops=batch["ops"]
            if not ops:
                atomic(base,"empty",state)
                break
            need(not truncated or len(ops)>1,"no omission control")
            print(job.name,n,"apply",len(ops),flush=True)
            result=call("commit_candidate",WRITE,batch=ops,dropLast=truncated)
        same_readback(state,result["before"])
        handle=checked(path)
        atomic(base,"write",dict(bound=seal(bound),snapshot=state,mutation=result,handle=handle))
        trial=read_copy(base,handle)
        target=clone(base,trial)
        print(job.name,n,"cold",flush=True)
        with editor(cli,target) as call:
            observed=call("read_after_restart",READ)
        same_readback(result["after"],observed)
        atomic(base,"cold",dict(state=observed,handle=checked(target)))
        try:
            accepted=verify_repair(state,observed,ops)
        except ValueError:
            accepted=False
        if truncated:
            need(not accepted and any(ops[-1] in g for g in inspect(observed)["ready"]),
                 "missing omission evidence")
        outcome=dict(accepted=accepted,source=parent,request=seal(bound),
                     cold=seal(observed),write=seal(result),omission=truncated)
        atomic(base,"outcome",outcome)
        parent=seal(outcome)
        need(data==read_copy(job,receipt),"checkpoint drift")
    atomic(job,"result",dict(release=False,tip=parent,attempts=n))


if __name__=="__main__":
    if sys.argv[1]=="scan":
        print(json.dumps(propose(json.load(sys.stdin))))
    else:
        need(OUT==OUT.resolve(),"unexpected redirect")
        native.OUT=OUT
        decide(directory(sys.argv[1]),sys.argv[2]=="1")
