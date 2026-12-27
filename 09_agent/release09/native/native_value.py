"""A known target is supplied to both write phases. This is not nominal inference."""
import argparse
from copy import deepcopy
import json

from native_release import directory,isolated,ready,pair_samples,need,load,sha,native
from pair_base import COMMON,READ,fixture
from arb_journal import execute,atomic,seal,read
from dual_grade import tagged,same_fault,checks
from loop_gate import same_readback

TARGETS={"power":("supply2","R1","0.1K","1K"),"logic":("controller","R4","10K","1K")}
WRITE=COMMON+fixture.MODIFY+r"""
if(schemas[0].page.length!==1)throw Error("single page required");
const before=await state();
const c=one(before.sch.components,A.mod.ref);
const p=one(before.attrs,A.mod.ref);
const rows=before.sch.netlist.rows.filter(x=>x.designator===A.mod.ref);
const body=one(await eda.pcb_PrimitiveComponent.getAll(),A.mod.ref);
const pads=one(before.pcb.components,A.mod.ref).pads;
if(!p.uniqueId||c.uniqueId!==p.uniqueId||body.primitiveLock||
   c.otherProperty?.Value!==A.mod.old||A.mod.old===A.mod.new||
   pads.length!==2||!["1","2"].every(pin=>rows.some(r=>String(r.pinNumber)===pin&&r.net&&
      pads.some(pad=>String(pad.padNumber)===pin&&pad.net===r.net)))||
   rows.length!==2||!rows.every(r=>r.uniqueId===p.uniqueId&&r.value===A.mod.old)||
   c.value!==A.mod.old||p.value!==A.mod.old)throw Error("ambiguous or locked target");
await alter(A.mod,null);
return {before,after:await state()};
"""


def project(original,ref,old,new):
    need(old and new and old!=new,"empty change")
    result=deepcopy(original)
    component=tagged(result["sch"]["components"],ref)
    layout=tagged(result["attrs"],ref)
    pads=tagged(result["pcb"]["components"],ref)["pads"]
    rows=[p for p in result["sch"]["netlist"]["rows"] if p["designator"]==ref]
    nets={str(p["pinNumber"]):p["net"] for p in rows}
    need(len(pads)==2 and set(nets)=={"1","2"} and all(nets.values()) and
         nets=={str(p["padNumber"]):p["net"] for p in pads},"pin binding")
    need(len(rows)==2 and component["uniqueId"]==layout["uniqueId"] and
         layout["uniqueId"] and all(p["uniqueId"]==layout["uniqueId"] for p in rows),
         "unbound target")
    for row in (component,layout,*rows):
        need(row["value"]==old,"unexpected target value")
        row["value"]=new
    need(component["otherProperty"]["Value"]==old,"unexpected device value")
    component["otherProperty"]["Value"]=new
    return result


def exercise(prefix,case):
    job=directory(prefix+"_"+case)
    key=TARGETS[case][0]
    original=pair_samples.upstream(key)
    cli=ready()
    if not job.exists():
        job.mkdir(parents=True)
        atomic(job,"known",dict(job=job.name,case=case,source=sha(original)))
    need(load(job/"known.json")["case"]==case,"case drift")
    need(not (job/"accepted.json").exists(),"finished")
    verify(job,True)
    native.sessions(cli)


def verify(job,live=False):
    bound=load(job/"known.json")
    key,ref,old,new=TARGETS[bound["case"]]
    data=pair_samples.upstream(key)
    need(bound["job"]==job.name and job.name.endswith("_"+bound["case"]) and
         bound["source"]==sha(data),"source drift")
    link=seal(bound)
    traces=[]
    for stage,source,dest in [("write1",old,new),("reopen1",None,new),
                              ("write2",new,old),("reopen2",None,old)]:
        if not (job/(stage+".json")).exists() and live:
            args={"mod":dict(ref=ref,old=source,new=dest)} if source else {}
            execute(job,stage,link,data,WRITE if source else READ,**args)
        checkpoint,state,saved=read(job,stage,link)
        need(checkpoint["source"]==sha(data),"changed stage source")
        if stage=="write1":
            original=state["before"]
            wanted=project(original,ref,old,new)
        elif stage=="write2":
            same_readback(previous,state["before"])
            wanted=original
        actual=state["after"] if source else state
        same_readback(wanted,actual)
        if not source:
            same_readback(previous,actual)
        if stage=="reopen2":
            same_fault(original,actual)
        traces.append(list(checks(actual)))
        link=seal(checkpoint)
        data=saved
        previous=actual
    need(sha(pair_samples.upstream(key))==bound["source"],"changed public archive")
    receipt=dict(scenario="known target",source=pair_samples.CASES[key][0],
                 before=list(checks(original)),steps=traces,reopened=2,
                 devices=len(original["pcb"]["components"]),pads=len(original["pcb"]["pads"]),
                 instances=1,schematic=True,board=True,netlistRows=2,
                 unselectedStable=True,restored=True,release=False)
    marker=dict(outcome=receipt,tip=link)
    if live:
        atomic(job,"accepted",marker)
    need(marker==load(job/"accepted.json"),"inconsistent receipt")
    return receipt


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("prefix")
    p.add_argument("case",choices=TARGETS)
    p.add_argument("--verify",action="store_true")
    args=p.parse_args()
    with isolated():
        if not args.verify:
            exercise(args.prefix,args.case)
        print(json.dumps(verify(directory(args.prefix+"_"+args.case))))
