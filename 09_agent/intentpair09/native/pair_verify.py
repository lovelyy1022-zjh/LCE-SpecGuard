"""Offline acceptance. This module may read the initial design and intervention manifest."""
import argparse
from collections import Counter
import json

from pair_base import HERE,directory,load,need,paired,read_copy,sha
from pair_samples import CASES,defects,upstream
from pair_run import anchor
from pair_policy import challenges,inspect,authorize,confirm,location,reverse
from loop_gate import project,same_readback,stable,checks,scan
from loop_verify import verify_objections
from arb_journal import read,seal
from dual_grade import same_fault


def grade_input(job):
    fixture=load(job/"fixture.json")
    case=fixture["case"]
    receipt=load(job/"written.json")
    need(fixture["closed"] and receipt["case"]==case and
         sha(upstream(case))==receipt["source"],"unexpected source")
    need(receipt["file"]==load(job/"input.json"),"changed trial input")
    read_copy(job,receipt["file"])
    read_copy(job,fixture["confirmed"])
    record=load(job/"injection.json")
    original=record["original"]
    observed=load(job/"confirmed.json")
    rounded=same_readback(record["missing"],observed)
    changes=defects(case)
    need(len(set(map(location,changes)))==len(changes),"duplicate target")
    expected=original
    for x in changes:
        expected=project(expected,x,True)
    stable(expected,observed)
    base=inspect(original)
    plan=inspect(observed)
    need(base["objections"]==plan["objections"],"introduced unresolved discrepancy")
    labels=[dict(ref=a["ref"],pin=a["pin"],old=a["new"],new=a["old"]) for a in changes]
    proposed=[a for g in plan["ready"]+plan["held"] for a in g]
    exact=[a for a in proposed if a in labels]
    row=dict(case=case,source=CASES[case][0],sheets=record["sheets"],
             devices=len(original["pcb"]["components"]),pads=len(original["pcb"]["pads"]),
             tracks=len(original["pcb"]["lines"]),linkedPins=base["linked"],
             controlProposals=sum(map(len,base["ready"]+base["held"])),
             objections=len(base["objections"]),sites=len(changes),exact=len(exact),
             extra=len(proposed)-len(exact),miswired=sum(bool(a["new"]) for a in changes),
             groups=list(map(len,plan["ready"])),conflicts=list(map(len,plan["held"])),
             vetoes=challenges(plan),baseline=checks(original),damaged=checks(observed),
             roundedMarker=rounded)
    return original,observed,changes,row


def independently_match(original,state,changes,accepted,aliases):
    """Recompute every pre/post partial board from pristine state and remaining ground truth."""
    repaired=set(map(location,accepted))
    need(len(repaired)==len(accepted),"repeated admission")
    need(all(any(location(a)==location(x) and a["old"]==x["new"] and a["new"]==x["old"]
                 for x in changes) for a in accepted),"wrong or extra repair")
    expected=original
    remaining=[]
    for x in changes:
        if location(x) not in repaired:
            expected=project(expected,x,True)
            remaining.append(dict(ref=x["ref"],pin=x["pin"],old=x["new"],new=x["old"]))
    stable(expected,state)
    reverse(state,accepted)
    verify_objections(state,aliases)
    actual=scan(state)["actions"]
    need(sorted(actual,key=location)==sorted(remaining,key=location),"inexact residual list")
    return len(remaining)


def verify(job):
    original,observed,changes,row=grade_input(job)
    bound=load(job/"bound.json")
    probe=bound["probe"]
    current,data,state=anchor(job,probe)
    need(bound==current and state==observed,"changed actuator input")
    plan=inspect(state)
    aliases=[(a["ref"],a["pin"],a["new"],a["old"]) for a in plan["objections"]]
    verify_objections(original,aliases)
    independently_match(original,state,changes,[],aliases)
    result=load(job/"result.json")
    count=result["decisions"]
    need(not result["release"] and 0<=count<=7 and not result["aborted"],"interrupted run")
    for label in ("apply","cold","decision","restart"):
        need(len(list(job.glob(label+"*.json")))==count,"missing or extra stage")
    tip=seal(bound)
    approved=[]
    steps=[]
    rejected=0

    def checkpoint(label,parent,source):
        marker,snapshot,binary=read(job,label,parent)
        need(marker["source"]==sha(source),"unrelated input")
        return seal(marker),snapshot,binary

    for i in range(1,count+1):
        note=load(job/f"decision{i}.json")
        need(note["index"]==i and note["parent"]==tip,"detached decision")
        need(load(job/f"restart{i}.json")==dict(exit=75,decision=seal(note)),"restart mismatch")
        batch=note["requested"]
        need(plan["ready"] and plan["ready"][0]==batch and
             authorize(plan,batch,seal(plan))=="allowed","invalid group choice")
        attempt,live,trial=checkpoint(f"apply{i}",tip,data)
        same_readback(state,live["before"])
        independently_match(original,live["before"],changes,approved,aliases)
        cold,after,trial=checkpoint(f"cold{i}",attempt,trial)
        same_readback(live["after"],after)
        need(attempt==note["attempt"] and cold==note["cold"],"stage substitution")
        partial=not note["accepted"]
        acted=batch[:-1] if partial else batch
        observed_count=independently_match(original,after,changes,approved+acted,aliases)
        branch=dict(selected=len(batch),persisted=len(acted),after=checks(after),
                    trialResidual=observed_count,rollback=partial)
        if partial:
            need(probe and approved and not rejected and i==2 and len(batch)>1 and
                 note["reason"]=="ValueError","unexpected failed group")
            try:
                confirm(state,after,batch)
            except ValueError:
                pass
            else:
                raise ValueError("partial group passed")
            # The parent must be the previous *accepted* checkpoint. The rejected
            # edits and the damaged input are both unsuitable rollback sources.
            tip,rollback,data=checkpoint(f"restore{i}",tip,data)
            same_readback(state,rollback)
            need(inspect(rollback)==plan,"restored the wrong residual")
            state=rollback
            rejected+=1
        else:
            need(not note["reason"],"unverified admission")
            confirm(state,live["after"],batch)
            confirm(state,after,batch)
            approved+=batch
            state=after
            tip=cold
            data=trial
        residual=independently_match(original,state,changes,approved,aliases)
        plan=inspect(state)
        need(note["tip"]==tip and note["retained"]==approved and
             note["remaining"]==plan and note["source"]==sha(data) and
             note["snapshot"]==seal(state),"wrong continuation point")
        branch.update(retained=len(approved),residual=residual,active=checks(state))
        steps.append(branch)
    need(tip==result["tip"] and result["accepted"]==len(approved),"bad final receipt")
    need(rejected==int(probe)==len(list(job.glob("restore*.json"))) and
         result["rejected"]==probe and not plan["ready"],"incomplete trial")
    unresolved=len(changes)-len(approved)
    need(unresolved==sum(map(len,plan["held"])),"unexplained leftover")
    status="complete" if not unresolved and not aliases else ("partial" if approved else "held")
    need(status==result["status"],"status drift")
    if status=="complete":
        same_fault(original,state)
    row.update(status=status,steps=steps,restarts=count,accepted=len(approved),
               residual=unresolved,rollback=rejected,final=checks(state),
               objectionsPreserved=len(aliases),unselectedStable=True)
    return row


def summarize(rows,supplement=None):
    need(len({r["source"] for r in rows})==len(rows),"repeated project")
    if supplement:
        need(supplement["source"] not in {r["source"] for r in rows},"repeated supplement")
    for r in [*rows,*([supplement] if supplement else [])]:
        need(r["sites"]==r["accepted"]+r["residual"] and r["unselectedStable"],
             "inconsistent acceptance")
        need(sum(s["rollback"] for s in r["steps"])==r["rollback"] and
             len(r["steps"])==r["restarts"],"inconsistent checkpoints")
    totals={key:sum(r[key] for r in rows) for key in
            ("sites","exact","extra","miswired","accepted","residual","rollback","restarts")}
    return dict(scope="reuse of native development designs",release=False,
                projects=len(rows),complete=sum(r["status"]=="complete" for r in rows),
                partial=sum(r["status"]=="partial" for r in rows),
                acceptedGroups=sum(not s["rollback"] for r in rows for s in r["steps"]),
                controlsWithProposals=sum(bool(r["controlProposals"]) for r in rows),
                controlsWithObjections=sum(bool(r["objections"]) for r in rows),
                supplementalReplay=supplement,
                recordedRejections=dict(Counter(x for r in rows for x in r["vetoes"])),
                cases=rows,**totals)


def review(names,supplement=None):
    return summarize([verify(directory(n)) for n in names],
                     verify(directory(supplement)) if supplement else None)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("jobs",nargs="+")
    p.add_argument("--supplement")
    p.add_argument("--verify-summary",action="store_true")
    args=p.parse_args()
    with paired():
        result=review(args.jobs,args.supplement)
        if args.verify_summary:
            need(json.loads(json.dumps(result))==json.loads((HERE/"summary.json").read_bytes()),
                 "public summary mismatch")
            print("verified native edits, preserved groups, selective rollback and residuals")
        else:
            print(json.dumps(result,indent=2))
