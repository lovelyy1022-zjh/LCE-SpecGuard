"""Independent offline grading of local checkpoints. No editor, model or network calls."""
import argparse
import json

from arb_fixture import HERE,EXAMPLES,directory,native_jobs,need,load,sha
from arb_journal import STAGES,anchor,read,seal,validate
from arb_appeal import objections
from arb_probe import verify
from arb_slots import diagonal_check
from rescan_review import assess_input
from role_grade import masked,nets,absent
from dual_grade import protect,qualify,checks,same_fault,tagged


def case(job):
    base,snapshot,proposal,stats=assess_input(job)
    bound,source,state=anchor(job)
    need(bound==load(job/"anchor.json") and snapshot==state and bound["plan"]==proposal,
         "root differs")
    _,lost,wrong,_,detached,_=EXAMPLES[stats["case"]]
    event=load(job/"restart.json") if (job/"restart.json").exists() else None
    outcome=load(job/"outcome.json")
    need(not outcome["release"],"unexpected promotion")
    parent=seal(bound)
    history={}
    receipts={}
    native_checks=[]
    for step in STAGES:
        if not (job/(step+".json")).exists():
            break
        marker,result,data=read(job,step,parent)
        need(marker["source"]==sha(source),"wrong stage input")
        proof=validate(step,result,history,state,proposal)
        history[step]=result
        receipts[step]=seal(marker)
        parent=seal(marker)
        source=data
        observed=result.get("state") or result.get("after")
        native_checks.append(checks(observed))
        if step in ("correct","reopen"):
            # The independent original must differ by exactly one unfilled component.
            protect(masked(base,{lost}),observed,set())
            need(absent(observed,lost) and nets(observed)==nets(base,{lost}),
                 "unexpected intermediate fault")
            if step=="reopen":
                history["verdict"]=proof
        elif step=="build":
            protect(base,observed,{lost})
        elif step=="final":
            history["review"]=proof

    if event:
        need(event["exit"]==75 and event["phase"] in receipts and
             event["checkpoint"]==receipts[event["phase"]],"unverified restart")
    need("reopen" in history,"no persisted intermediate scan")
    result=history["verdict"]
    witnessed=history["reopen"]["state"]
    evidence=dict(input=objections(state,proposal),checkpoint=objections(witnessed,proposal))
    need([r["decision"] for r in evidence["input"][:2]]==["supported"]*2 and
         [r["decision"] for r in evidence["checkpoint"][:2]]==["refuted"]*2,
         "unsubstantiated correction")
    success=outcome["action"]=="staged"
    if success:
        need(parent==outcome["tip"] and outcome["review"]==history["review"] and
             outcome["decision"]==result["decision"] and
             not (job/"rollback.json").exists(),"unverified review")
        saved,reopened=history["repour"]["after"],history["final"]["state"]
        for candidate in (saved,reopened):
            qualify(base,candidate,{lost,wrong,detached})
            protect(base,candidate,{lost})
        for k in ("sch","pcb"):
            for ref in (lost,wrong,detached):
                need(tagged(saved[k]["components"],ref)["primitiveId"]==
                     tagged(reopened[k]["components"],ref)["primitiveId"],"reopen identity")
        need(tagged(saved["attrs"],lost)["uniqueId"]==tagged(reopened["attrs"],lost)["uniqueId"],
             "reopened link")
        evidence["final"]=objections(reopened,proposal)
        need(len(evidence["final"])==3 and all(c["decision"]=="refuted" for c in evidence["final"]),
             "unresolved objection")
    else:
        need(outcome["action"]=="restored" and outcome["stable"],"missing recovery")
        marker,reopened,_=read(job,"rollback",seal(bound))
        need(marker["source"]==bound["source"],"invalid rollback input")
        same_fault(snapshot,reopened)
    return dict(**stats,stages=list(receipts),checks=native_checks,mode=result["decision"],
                posthocGeometry=diagonal_check(witnessed,base,lost),
                restart=event["phase"] if event else None,restored=not success,accepted=success,
                protected=True,checkpointResidual=True,objections=evidence,
                reason=outcome.get("reason"),review=outcome.get("review"),release=False,
                reopenedPads=len(reopened["pcb"]["pads"]),reopenedTracks=len(reopened["pcb"]["lines"]))


def review(names,negative=None):
    rows=[case(directory(item)) for item in names]
    need(len({row["case"] for row in rows})==len(rows),"duplicate case")
    controls={}
    for r in rows:
        need(controls.setdefault(r["index"],r["normalAlert"])==r["normalAlert"],"unstable controls")
    result=dict(scope="native development",cases=rows,designs=len(controls),
                normalAlerts=sum(controls.values()),restartCount=sum(bool(r["restart"]) for r in rows),
                accepted=sum(r["accepted"] for r in rows),rollback=sum(r["restored"] for r in rows),
                exact=sum(r["exactSites"] for r in rows),total=sum(r["sites"] for r in rows))
    if negative:
        need(set(negative)<=set(names),"outside group")
        result["manifestTests"]=verify(*(directory(x) for x in negative))
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("jobs",nargs="+")
    parser.add_argument("--probe",nargs=2)
    parser.add_argument("--compare",action="store_true")
    args=parser.parse_args()
    with native_jobs():
        stats=review(args.jobs,args.probe)
        if args.compare:
            expected=json.loads((HERE/"summary.json").read_bytes())
            need(json.loads(json.dumps(stats))==expected,"summary differs")
            print("all local native checkpoints verified")
        else:
            print(json.dumps(stats,indent=2))
