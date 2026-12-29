"""Run the frozen proposals against reopened, disposable inputs only."""
import json
import subprocess
import sys

from replay_capture import (HERE,BASE,read_copy,trial_root,ready,native,native_record,need,
                            atomic,editor,clone,directory,sha,load,WRITE,READ,bom,supply,
                            bridge,seal,CASES)
from replay_identity import bind,verify


def choose(state,nominal):
    script="native_bom_scan.py" if nominal else "blind_scan.py"
    data=dict(state=state,list=supply().hex()) if nominal else state
    p=subprocess.run([sys.executable,"-B","-X","utf8",str(BASE/script),"scan"],
                     input=json.dumps(data).encode(),capture_output=True,check=True)
    return json.loads(p.stdout)["ops"]


def assess(record,nominal):
    try:
        batch=record["ops"]
        proof=verify(record["state"],record["edit"]["before"],record["edit"]["after"],
                     record["cold"],batch,nominal)
        need(choose(record["state"],nominal)==batch and not choose(record["cold"],nominal),
             "new proposal or leftover")
        return dict(accepted=True,identity=proof)
    except ValueError as exc:
        return dict(accepted=False,reason=str(exc))


def lock():
    files=[HERE/"replay_identity.py",HERE/"replay_worker.py",HERE/"replay_capture.py",
           BASE/"blind_scan.py",BASE/"native_bom_scan.py",BASE/"native_bom_trial.py"]
    return {f.name:sha(f.read_bytes().replace(b"\r\n",b"\n")) for f in files}


def repair(case):
    job=directory(case)
    nominal=case=="values"
    work=job/"review"
    work.mkdir()
    handle=load(job/"input.json")
    data=read_copy(job,handle)
    atomic(work,"lock",dict(input=sha(data),files=lock()))
    cli=native.LcedaCli(tmp=work/"cli")
    trial=clone(work,data)
    print(case,"review",flush=True)
    with editor(cli,trial) as call:
        state=bridge(call,"cold_review",READ)
        ops=choose(state,nominal)
        need(0<len(ops)<=6,"no eligible transaction")
        signatures=bind(state,ops)
        atomic(work,"plan",dict(state=state,ops=ops,binding=signatures))
        code,keys=(bom.BATCH,dict(mod=ops)) if nominal else (WRITE,dict(batch=ops,dropLast=False))
        edit=bridge(call,"commit_review",code,**keys)
    proposed=native_record(trial)
    atomic(work,"mutation",dict(edit=edit,copy=proposed))
    reread=clone(work,read_copy(work,proposed))
    print(case,"cold",flush=True)
    with editor(cli,reread) as call:
        final=bridge(call,"cold_validation",READ)
    atomic(work,"reopen",dict(state=final,copy=native_record(reread)))
    record=dict(state=state,edit=edit,ops=ops,cold=final)
    outcome=assess(record,nominal)
    need(data==read_copy(job,handle),"source modified")
    atomic(work,"outcome",dict(digest=seal(record),decision=outcome,release=False))
    print(case,outcome,flush=True)


if __name__=="__main__":
    trial_root()
    cli=ready()
    for name in sys.argv[1:]:
        need(name in CASES,"unknown trial")
        repair(name)
    native.sessions(cli)
