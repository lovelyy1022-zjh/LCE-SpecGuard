"""Validate cold reads against the original baseline. No production release."""
import argparse
from copy import deepcopy
import json
from replay_capture import (HERE,need,directory,seal,manifest,prior,sha,load,
                            read_copy,CASES,bom,request,source)
from replay_worker import assess,lock,bind,choose
from replay_saved import activate,archive
from pair_verify import independently_match
from dual_grade import same_fault,tagged
from loop_gate import stable,checks,project
def challenge(record,nominal):
    """Tamper only with in-memory copies of a completed real trial."""
    cold=record["state"]
    ops=record["ops"]
    touched={a["ref"] for a in ops}
    idle=[r for r in cold["attrs"] if r["designator"] not in touched and r["uniqueId"]]
    protected=next((r for r in cold["attrs"] if r["uniqueId"]==""),None)
    x,y=[r["designator"] for r in idle[:2]]
    checks_run=[]

    def veto(label,mutate):
        altered=deepcopy(record)
        mutate(altered)
        rejection=assess(altered,nominal)
        need(not rejection["accepted"],"unselected edit escaped: "+label)
        checks_run.append(label)

    def change(r,field,value):
        tagged(r["cold"]["attrs"],x)[field]=value

    veto("duplicate-pcb-id",lambda r:change(r,"uniqueId",idle[1]["uniqueId"]))
    veto("forged-pcb-id",lambda r:change(r,"uniqueId","unrelated"))
    veto("unselected-value",lambda r:change(r,"value","unexpected"))
    veto("package",lambda r:change(r,"footprint",{"name":"unknown"}))
    veto("unselected-coordinate",lambda r:tagged(
        r["cold"]["pcb"]["components"],x).update(x=-1e8))
    veto("replacement-character",lambda r:tagged(
        r["cold"]["attrs"],x).update(value="bad\ufffd"))
    veto("netlist-id",lambda r:next(p for p in r["cold"]["sch"]["netlist"]["rows"]
        if p["designator"]==y).update(uniqueId=idle[0]["uniqueId"]))

    def swap(r):
        attrs=r["cold"]["attrs"]
        a=tagged(attrs,x)
        b=tagged(attrs,y)
        a["uniqueId"],b["uniqueId"]=b["uniqueId"],a["uniqueId"]

    veto("swapped-pcb-ids",swap)
    if protected:
        ref=protected["designator"]
        veto("foreign-alias",lambda r:tagged(
            r["edit"]["after"]["attrs"],ref).update(uniqueId="UNIQUE"+x))
        veto("persisted-alias",lambda r:tagged(
            r["cold"]["attrs"],ref).update(uniqueId="UNIQUE"+ref))
        veto("changed-unbound-value",lambda r:tagged(
            r["cold"]["attrs"],ref).update(value="replacement"))
        veto("quarantined-target",lambda r:r["ops"][0].update(ref=ref))
    return checks_run


def reference(case):
    key=CASES[case]
    with prior():
        base=load(directory("qual_"+key)/"read.json")["state"]
    need(sha(source(case))==manifest()[key]["sha256"],"archive mismatch")
    if case=="values":
        changes=bom.INJECT
        expected=bom.expected(base,changes)
    else:
        changes=request(case)[1]["ops"]
        expected=base
        for change in changes:
            expected=project(expected,change,True)
    return base,changes,expected


def judge(case):
    job=directory(case)
    work=job/"review"
    condition=load(work/"lock.json")
    damaged=read_copy(job,load(job/"input.json"))
    need(damaged==archive(case) and condition==dict(input=sha(damaged),files=lock()),
         "different source or scan")
    nominal=case=="values"
    frozen=load(work/"plan.json")
    ops=frozen["ops"]
    before=frozen["state"]
    need(frozen["binding"]==bind(before,ops) and ops==choose(before,nominal),"stale choice")
    edit=load(work/"mutation.json")
    opened=load(work/"reopen.json")
    for mark in edit,opened:
        read_copy(work,mark["copy"])
    final=opened["state"]
    trace=dict(state=before,edit=edit["edit"],ops=ops,cold=final)
    decision=assess(trace,nominal)
    need(load(work/"outcome.json")==dict(digest=seal(trace),decision=decision,release=False),
         "decision mismatch")
    base,edits,expected=reference(case)
    stable(expected,before)
    need(not choose(base,nominal),"control proposed a change")
    want=[dict(a,new=a["old"],old=a["new"]) for a in edits]
    need(len(want)==len(ops) and all(a in ops for a in want),"inexact or unsolicited fix")
    if not nominal:
        need(independently_match(base,final,edits,ops,[])==0,"residual pin issue")
    stable(base,final)
    same_fault(base,final)
    controls=challenge(trace,nominal)
    return dict(case=case,source=CASES[case],mode="BOM" if nominal else "pins",
                devices=len(base["attrs"]),checks=[list(checks(s)) for s in (base,before,final)],
                sites=len(edits),exact=len(ops),digest=seal(trace),input=sha(damaged),
                release=False,independentlyEquivalent=True,decision=decision,negative=controls)


def audit():
    activate()
    rows=[judge(case) for case in CASES]
    return dict(phase="development replay of saved native copies",release=False,
                files=lock(),attempts=rows)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    result=audit()
    if args.verify:
        need(json.loads((HERE/"summary.json").read_bytes())==result,"receipt drift")
        print("verified damaged inputs, real editor writes, independent cold reads and controls")
    else:
        print(json.dumps(result,indent=2))
