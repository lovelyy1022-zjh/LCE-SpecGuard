"""Recompute anonymous aggregate evidence offline. No editor or solver modifications."""
import argparse
import json

from ablate_visible import ablate
from assess_visible import evaluate
from isolated import workspace, directory, native, load, need
from operate import safe_to_keep
from physical_visible import physical
from present_only import wire_contacts


def report(job, early, partial, staged):
    folders=[native.isolate(job/directory(name).name) for name in (early,partial,staged)]
    need(len(set(folders))==3,"duplicate trial")
    view=load(folders[0]/"view.json")
    proposal=load(folders[0]/"decision.json")
    need(all((d/n).read_bytes()==(folders[0]/n).read_bytes()
             for d in folders[1:] for n in ("view.json","decision.json")),"different diagnosis")
    labels=load(job/"fixture.json")["refs"]
    text=json.dumps(view).casefold()
    need(not any(ref.casefold() in text for ref in labels),"reference present in view")
    actions=proposal["actions"]
    need(len(actions)==2,"two actions required")
    injection=load(job/"injection.json")
    need(injection["fills"] and injection["cutFills"],"missing fixture repour")
    results={}
    for label,folder in zip(("sameSession","withheldAction","separateSessions"),folders):
        write=load(folder/"write.json")
        edited=load(folder/"edited.json")
        # The first observed control predates the explicit CLI flag. Require
        # both on-canvas fill results and no inter-session precursor for it.
        need(write["partial"]==(label=="withheldAction"),"invalid actuator scope")
        need(("prior" in edited)==(label=="separateSessions"),"wrong session type")
        need(("initial" in edited)==(label!="withheldAction"),"wrong refresh count")
        result=evaluate(job,folder)
        result["gatePassed"]=safe_to_keep(job,folder)
        need(not result["accepted"] or result["gatePassed"],"guard conflict")
        result["lines"]=[len(s["pcb"]["lines"]) for s in
                         (injection["original"],edited["after"],load(folder/"reopened.json"))]
        if label=="withheldAction":
            left=load(folder/"followup.json")["actions"]
            result["identifiedWithheldAction"]=left==actions[-1:]
        results[label]=result
    counts={}
    for action in actions:
        peers=[p for p in view["templates"] if all(p[k]==action[k]
                                                for k in ("part","value","footprint"))]
        need(action["peer"] in [p["ref"] for p in peers],"unseen template")
        counts[action["evidence"]["kind"]]=len(peers)
    return dict(developmentReplay=True,distinctSampleBoards=1,newHoldoutBoards=0,
                faultSets=1,missingBoth=len(actions),targetLabelsInView=0,
                sameVisibleDecision=True,currentTemplates=len(view["templates"]),
                openWireContacts=len(wire_contacts(view)),matchingTemplates=counts,
                ablation=ablate(view),trials=results,physical=physical(job,folders[2]),
                releaseReady=False)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("job")
    p.add_argument("--early",default="full")
    p.add_argument("--partial",default="partial")
    p.add_argument("--staged",default="staged")
    args=p.parse_args()
    with workspace():
        print(json.dumps(report(directory(args.job),args.early,args.partial,args.staged),
                         indent=2,ensure_ascii=False,allow_nan=False))
