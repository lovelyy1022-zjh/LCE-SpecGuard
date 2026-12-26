"""Offline independent comparison of reopened native copies with the source snapshots."""
import argparse
import json
from copy import deepcopy

from rescan_fixture import HERE, CASES, native, directory, need, load, read_copy, sha, zone
from dual_grade import (protect, qualify, checks, own, same_fault,
                        tagged, terminals)
from role_grade import masked, nets, absent
from rescan_run import diagnose, active, acceptable


def prove_injection(base,observed,case):
    _,lost,wrong,value,detached,pin=CASES[case]
    expected=masked(base,{lost}) if lost else base
    need(not lost or absent(observed,lost),"incomplete omission")
    need(len(observed["pcb"]["pads"])==len(expected["pcb"]["pads"]),"pad count")
    need(nets(observed)==nets(base,{lost}),"other net changed")
    if wrong:
        # Reproduce just the declared interventions, then compare the entire visible snapshot.
        expected=deepcopy(expected)
        sch=tagged(expected["sch"]["components"],wrong)
        attr=tagged(expected["attrs"],wrong)
        need(sch["value"]==attr["value"]!=value,"invalid baseline")
        sch["value"]=sch["otherProperty"]["Value"]=attr["value"]=value
        b=tagged(expected["pcb"]["components"],detached)
        # PCB_READ returns null on the component digest and "" on the pad itself.
        for pads,empty in [(b["pads"],None),(own(expected["pcb"],b),"")]:
            pad,=[p for p in pads if str(p["padNumber"])==pin]
            need(pad["net"],"pad was already empty")
            pad["net"]=empty
    protect(expected,observed,set())


def assess_input(job):
    evidence=load(job/"fixture.json")
    case=evidence["case"]
    index,lost,wrong,new_value,detached,pin=CASES[case]
    cli=native.LcedaCli(tmp=job/"cli")
    data,archive=native.source(cli,index)
    need(archive==evidence["archive"] and sha(data)==evidence["original"],"archive drift")
    need(evidence["sessionsClosed"] and evidence["input"]==load(job/"input.json"),"input")
    for key in ("input","confirmed"):
        read_copy(job,evidence[key])
    record=load(job/"injection.json")
    base=record["original"]
    damaged=load(job/"confirmed.json")
    same_fault(record["missing"],damaged)
    prove_injection(base,record["missing"],case)
    prove_injection(base,damaged,case)
    proposed=diagnose(damaged)
    label=tagged(base["sch"]["components"],lost) if lost else None
    def peer(p):
        return all(p[k]==label[k] for k in ["componentName","footprint","value"])
    equivalent=sum(peer(p) for p in damaged["sch"]["components"]) if label else None
    package=sum(p["designator"].startswith(lost[0]) and p["footprint"]==label["footprint"]
                for p in damaged["sch"]["components"]) if label else None
    predicted=proposed["missing"]
    missingId=predicted["review"] and predicted["hints"]==[lost]
    goodValue=(proposed["wrong"]==[dict(ref=wrong,old=new_value,
               new=tagged(base["sch"]["components"],wrong)["value"])]) if wrong else None
    if detached:
        b=tagged(base["pcb"]["components"],detached)
        pad,=[p for p in own(base["pcb"],b) if str(p["padNumber"])==pin]
        goodOpen=proposed["opens"]==[dict(ref=detached,old="",new=pad["net"],pin=pin)]
    else:
        goodOpen=None
    control=diagnose(base)
    row=dict(case=case,index=index,normalAlert=active(control) or bool(control["actions"]),
        injectionVerified=True,templatePeers=equivalent,samePackage=package,
        missingAlert=predicted["review"],missingExact=bool(missingId),
        flagPair=predicted["flagPair"],terminalPair=predicted["terminalPair"],
        array=predicted["array"],numbering=bool(predicted["hints"]),
        valueExact=goodValue,openExact=goodOpen,exactSites=int(missingId)+int(bool(goodValue))+
        int(bool(goodOpen)),sites=3 if wrong else int(bool(lost)),
        originalChecks=checks(base),damageChecks=checks(damaged),
        pads=[len(s["pcb"]["pads"]) for s in (base,damaged)],
        tracks=[len(s["pcb"]["lines"]) for s in (base,damaged)])
    return base,damaged,proposed,row


def verify_trial(job,probe=False,resume=False):
    base,damaged,plan,row=assess_input(job)
    trial=job/("continuation" if resume else ("probe" if probe else "candidate"))
    if resume:
        previous=verify_trial(job)
        parent=job/"candidate"
        cp=load(trial/"checkpoint.json")
        need(previous["rollback"] and previous["correctionVerified"] and
             previous["residualExact"] and cp["source"]==load(parent/"write.json")["file"]
             and cp["remaining"]==load(parent/"residual.json"),"invalid checkpoint")
        read_copy(parent,cp["source"])
    outcome=load(trial/"outcome.json")
    need(not outcome["release"] and load(trial/"plan.json")==plan,"proposal or policy drift")
    row.update(probe=probe,written=False,verified=False,rollback=False,release=False)
    if not (trial/"write.json").exists():
        need(not probe and not outcome["staged"] and not outcome["rollback"]
             and not (trial/"created.json").exists(),"undocumented write")
        return row
    receipt=load(trial/"write.json")
    need(receipt["sessionsClosed"] and receipt["probe"]==probe and
         receipt["inputHash"]==sha(read_copy(job,load(job/"input.json"))),"trial copy")
    read_copy(trial,receipt["file"])
    if receipt["first"]:
        read_copy(trial,receipt["first"])
    created=load(trial/"created.json")
    edit=load(trial/"edited.json")
    final=load(trial/"reopened.json")
    after=edit["after"]
    _,lost,wrong,_,detached,_=CASES[row["case"]]
    selected={wrong,detached}
    if not probe:
        selected.add(lost)
    for state in (created["after"],after,final):
        protect(damaged,state,selected)
    for state in (after,final):
        for ref in (wrong,detached):
            need(terminals(base,ref)==terminals(state,ref),"value/pad not restored")
    follow=diagnose(final)
    need(follow==load(trial/"residual.json"),"changed residual scan")
    gate=all(acceptable(damaged,s,plan) for s in [after,final])
    if probe or (created.get("failure") and not created["placed"]):
        need(not gate and not follow["wrong"] and not follow["opens"] and
             follow["missing"]["review"],"independent scan missed residual")
        for state in (after,final):
            protect(masked(base,{lost}),state,set())
            need(absent(state,lost) and nets(state)==nets(base,{lost}),"unexpected residual")
    kept=(not probe and not created.get("failure") and not edit.get("failure") and gate)
    need(kept==outcome["staged"] and kept!=outcome["rollback"],"inconsistent gate")
    if kept:
        need(receipt["first"] and created["placed"]==created["created"]==[lost]
             and edit["fills"]>0,"missing rebuild")
        for state in (after,final):
            qualify(base,state,selected)
            # Existing corrections retain all other symbol and pad properties.
            protect(base,state,{lost})
        for k in ("pcb","sch"):
            for ref in selected:
                need(tagged(after[k]["components"],ref)["primitiveId"]==
                     tagged(final[k]["components"],ref)["primitiveId"],"reopen changed identity")
        need(tagged(after["attrs"],lost)["uniqueId"]==tagged(final["attrs"],lost)["uniqueId"],
             "reopen changed cross-document identity")
    else:
        restore=load(trial/"restore.json")
        need(restore["sessionsClosed"] and restore["sourceHash"]==receipt["inputHash"],
             "failed rollback")
        read_copy(trial,restore["file"])
        same_fault(restore["state"],damaged)
        need(diagnose(restore["state"])==plan,"rollback diagnosis changed")
    row.update(written=True,verified=kept,rollback=not kept,unselected=True,gate=gate,
               editorFailure=bool(created.get("failure") or edit.get("failure")),
               correctionVerified=True,residualAlert=active(follow),
               residualExact=follow["missing"]["review"] and follow["missing"]["hints"]==[lost],
               firstChecks=checks(created["after"]),saveChecks=checks(after),
               reopenChecks=checks(final),finalPads=len(final["pcb"]["pads"]),
               finalTracks=len(final["pcb"]["lines"]))
    return row


def review(names,probe=None,resume=None):
    rows=[verify_trial(directory(n)) for n in names]
    need(len({r["case"] for r in rows})==len(rows),"duplicate use")
    controls={}
    for r in rows:
        need(controls.setdefault(r["index"],r["normalAlert"])==r["normalAlert"],
             "control differs across repeat sessions")
    triples=[r for r in rows if r["sites"]==3]
    result=dict(scope="development",cases=rows,distinctSources=len(controls),
                controlAlerts=sum(controls.values()),reopened=len(rows),
                triples=len(triples),triplePass=sum(r["verified"] for r in triples),
                exactSites=sum(r["exactSites"] for r in rows),sites=sum(r["sites"] for r in rows),
                release=False)
    if probe:
        need(probe in names,"probe outside cases")
        result["residualProbe"]=verify_trial(directory(probe),True)
    if resume:
        need(resume in names,"continuation outside cases")
        result["continuation"]=verify_trial(directory(resume),resume=True)
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("jobs",nargs="+")
    p.add_argument("--probe")
    p.add_argument("--resume")
    p.add_argument("--verify-summary",action="store_true")
    a=p.parse_args()
    with zone():
        rows=review(a.jobs,a.probe,a.resume)
        if a.verify_summary:
            expected=json.loads((HERE/"summary.json").read_bytes())
            need(expected==json.loads(json.dumps(rows)),"native report drift")
            print("matched all local native receipts")
        else:
            print(json.dumps(rows,indent=2))
