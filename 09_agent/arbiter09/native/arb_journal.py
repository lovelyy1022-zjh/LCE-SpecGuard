"""A single writer with one immutable, fsynced commit per completed editor session."""
import json
import os
import re
import uuid

from arb_fixture import (native,load,read_copy,checked,clone,editor,need,sha,COMMON)
from arb_gate import seal,diagnose,rescan,arbitration,inspect
from dual_grade import same_fault
from rescan_run import PAIR,REBUILD,REFLOW
from material import CAPTURE_BOUNDS

STAGES=("correct","reopen","build","repour","final")
PROOF=COMMON+"const stateRead=await state();const physical=await(async()=>{"+CAPTURE_BOUNDS+(
    "})();return {state:stateRead,physical};")


def anchor(job):
    handle=load(job/"input.json")
    source=read_copy(job,handle)
    state=load(job/"confirmed.json")
    bound=dict(job=job.name,source=sha(source),snapshot=seal(state),plan=diagnose(state))
    return bound,source,state


def atomic(folder,key,value):
    """Never overwrite a committed marker. Refuse partially written records."""
    final=native.isolate(folder/(key+".json"))
    temporary=native.isolate(folder/(key+"-"+uuid.uuid4().hex+".part"))
    with temporary.open("xb") as stream:
        stream.write(json.dumps(value,sort_keys=True,allow_nan=False).encode())
        stream.flush()
        os.fsync(stream.fileno())
    # Windows rename fails if the final marker exists. Elsewhere use a
    # non-replacing hard link. A crash before publication leaves only .part.
    if os.name=="nt":
        os.rename(temporary,final)
    else:
        os.link(temporary,final)
        temporary.unlink()


def check_marker(mark,stage,parent,job):
    need(mark["stage"]==stage and mark["parent"]==parent and mark["job"]==job,
         "foreign or stale checkpoint")
    need(re.fullmatch(stage+"-[0-9a-f]{12}",mark["directory"]) and mark["closed"] is True,
         "bad checkpoint identity")


def read(job,stage,parent,override=None):
    mark=load(job/(stage+".json")) if override is None else override
    check_marker(mark,stage,parent,job.name)
    folder=native.isolate(job/mark["directory"])
    result=load(folder/"state.json")
    need(seal(result)==mark["snapshot"],"state digest mismatch")
    data=read_copy(folder,mark["copy"])
    return mark,result,data


def execute(job,stage,parent,source,script,**args):
    name=stage+"-"+uuid.uuid4().hex[:12]
    folder=native.isolate(job/name)
    folder.mkdir()
    path=clone(folder,source)
    need(checked(path)["sha"]==sha(source),"wrong stage input")
    cli=native.LcedaCli(tmp=folder/"cli")
    print(job.name,stage,flush=True)
    with editor(cli,path) as call:
        result=call("native_"+stage,script,**args)
    atomic(folder,"state",result)
    mark=dict(job=job.name,stage=stage,parent=parent,directory=name,source=sha(source),
              copy=checked(path),closed=True,snapshot=seal(result))
    atomic(job,stage,mark)
    return read(job,stage,parent)


def validate(stage,result,history,state,report):
    if stage=="correct":
        need(not result.get("failure"),"failed corrections")
        rescan(state,result["after"],report)
    elif stage=="reopen":
        same_fault(history["correct"]["after"],result["state"])
        rescan(state,result["state"],report)
        return arbitration(result["state"],result["physical"])
    elif stage=="build":
        wanted=[a["ref"] for a in history["verdict"]["actions"]]
        need(wanted and not result.get("failure") and
             wanted==result["created"]==result["placed"],"native rebuild failed")
    elif stage=="repour":
        need(result["fills"]>0 and not result.get("failure"),"failed repour")
    elif stage=="final":
        plan,=history["verdict"]["actions"]
        before=history["reopen"]
        return inspect(before["state"],before["physical"],plan,result["state"],result["physical"])


def inputs(stage,history,plan):
    if stage=="correct":
        return PAIR,dict(wrong=plan["wrong"][0],open=plan["opens"][0])
    if stage=="reopen":
        return PROOF,dict(refs=[],baseline=False)
    actions=history["verdict"]["actions"]
    need(len(actions)==1,"insufficient missing evidence")
    if stage=="build":
        return REBUILD,dict(plan=actions,whole=False)
    if stage=="repour":
        return REFLOW,dict(plan=actions)
    if stage=="final":
        return PROOF,dict(refs=[a["ref"] for a in actions],baseline=False)
    raise ValueError("unknown stage")
