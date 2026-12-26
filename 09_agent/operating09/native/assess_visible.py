"""Post-decision verifier. This is the only consumer of the intact design outside injection."""
import argparse
import json

from isolated import workspace, directory, native, load, read_copy, need, sha
from visible import project, decide
from dual_fixture import INDEX
from dual_grade import (canon, checks, drc, qualify, match_missing, same_fault, protect,
                        terminals, tagged)


def exact_part(base, state, ref):
    try:
        return terminals(base,ref)==terminals(state,ref)
    except (KeyError,ValueError):
        return False


def evaluate(job, trial):
    source=load(job/"fixture.json")
    injection=load(job/"injection.json")
    confirmed=load(job/"confirmed.json")
    before=injection["original"]
    labels=set(source["refs"])
    need(labels and source["sessionClosed"],"invalid fixture")
    cli=native.LcedaCli(tmp=trial/"cli")
    data,archive=native.source(cli,INDEX)
    need(archive==source["archive"] and sha(data)==source["original"],"source changed")
    read_copy(job,source["confirmed"])
    fault=read_copy(job,source["input"])
    for state in (injection["missing"],confirmed):
        match_missing(before,state,labels)
    same_fault(injection["missing"],confirmed)
    view=load(trial/"view.json")
    need(view==project(confirmed),"planner input mismatch")
    proposal=load(trial/"decision.json")
    need(proposal==decide(view),"non-reproducible decision")
    actions=proposal["actions"]
    if not actions:
        return dict(accepted=False,abstained=True,targets=len(labels),restored=0)
    write=load(trial/"write.json")
    need(write["sessionsClosed"] and write["inputHash"]==sha(fault),"source receipt")
    read_copy(trial,write["file"])
    response=load(trial/"edited.json")
    after=response["after"]
    final=load(trial/"reopened.json")
    followup=load(trial/"followup.json")
    need(followup==decide(project(final)),"residual decision mismatch")
    stages=[before,injection["missing"],confirmed,after,final]
    proposed={x["ref"] for x in actions}
    executed={x["ref"] for x in (actions[:-1] if write["partial"] else actions)}
    restored={ref for ref in labels if all(exact_part(before,s,ref) for s in [after,final])}
    reasons=set()
    fills=[response["fills"]]
    created_drc=None
    if "initial" in response:
        fills.insert(0,response["initial"])
    if "prior" in response:
        read_copy(trial,response["prior"])
        created=load(trial/"created.json")
        need(not created.get("failure") and all(created[k]==response[k]
             for k in ("created","placed")),"staging history mismatch")
        need(not write["partial"] and not write["early"],"unexpected refresh")
        fills.insert(0,created["fills"])
        created_drc=checks(created["after"])[0]
        try:
            protect(before,created["after"],labels)
            need(all(exact_part(before,created["after"],r) for r in labels),"initial placement")
        except ValueError:
            reasons.add("intermediate drift")
    if any(type(v)!=int or v<=0 for v in fills):
        reasons.add("missing native repour")
    if write["partial"] or write["submitted"]!=len(labels):
        reasons.add("incomplete plan")
    if proposed!=labels or len(actions)!=len(labels):
        reasons.add("scope")
    if response.get("failure") or set(response["created"])!=executed or set(response["placed"])!=executed:
        reasons.add("native write")
    if followup["status"]!="no_action" or followup["actions"]:
        reasons.add("residual")
    protected=True
    for state in (after,final):
        if canon(drc(before))!=canon(drc(state)):
            reasons.add("native DRC changed")
        try:
            protect(before,state,labels)
        except ValueError:
            protected=False
            reasons.add("unselected drift")
        try:
            qualify(before,state,labels)
        except ValueError as exc:
            reasons.add(str(exc))
    for ref in restored:
        for side in ("sch","pcb"):
            x=tagged(after[side]["components"],ref)
            y=tagged(final[side]["components"],ref)
            need(x["primitiveId"]==y["primitiveId"],"reopen target identity")
        need(tagged(after["attrs"],ref)["uniqueId"]==tagged(final["attrs"],ref)["uniqueId"],
             "reopen target link")
    need(reasons or restored==labels,"invalid success")
    recovery=False
    if (trial/"recovery.json").exists():
        proof=load(trial/"recovery.json")
        need(reasons and proof["sessionsClosed"] and proof["beforeOpen"]==sha(fault),"rollback receipt")
        read_copy(trial,proof["file"])
        same_fault(confirmed,proof["state"])
        need(proposal==decide(project(proof["state"])),"rollback inference")
        recovery=True
    return dict(accepted=not reasons,abstained=False,targets=len(labels),inferred=len(actions),
        correctReferences=len(proposed & labels),submitted=write["submitted"],restored=len(restored),
        residualCandidates=len(followup["actions"]),reasons=sorted(reasons),recoveryConfirmed=recovery,
        fillCounts=fills,intermediateDrc=created_drc,
        unselectedUnchanged=protected,archiveUnchanged=True,damagedUnchanged=True,sessionsClosed=True,
        schematic=[len(s["sch"]["components"]) for s in stages],pcb=[len(s["pcb"]["components"]) for s in stages],
        pads=[len(s["pcb"]["pads"]) for s in stages],drc=[checks(s)[0] for s in stages],
        erc=[checks(s)[1] for s in stages],releaseReady=False)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("job")
    parser.add_argument("trial")
    args=parser.parse_args()
    with workspace():
        job=directory(args.job)
        print(json.dumps(evaluate(job,native.isolate(job/directory(args.trial).name))))
