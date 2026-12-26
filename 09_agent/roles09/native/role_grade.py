"""Grade component identity, support, exact nets and remaining failures after all decisions."""
import argparse
import json
from role_fixture import (directory,native,load,need,sha,read_copy)
from role_run import gaps
from visible import project,decide
from dual_grade import (protect,canon,terminals,same_fault,drc,checks,tagged,own)
from operate import safe_to_keep


def masked(state,refs):
    """Hide any number of pins on selected components, including multi-pin connectors."""
    pcb=state["pcb"]
    selected=[c for c in pcb["components"] if c["designator"] in refs]
    remove=set()
    for c in selected:
        pads=own(pcb,c)
        need(len(pads)==c["padCount"],"pad ownership")
        remove.update(p["primitiveId"] for p in pads)
    keep=lambda rows:[r for r in rows if r["designator"] not in refs]
    return dict(state,pcb=dict(pcb,components=keep(pcb["components"]),
                               pads=[p for p in pcb["pads"] if p["primitiveId"] not in remove]),
                sch=dict(state["sch"],components=keep(state["sch"]["components"])),
                attrs=keep(state["attrs"]),sc=keep(state["sc"]))


def nets(s,remove=()):
    result={}
    for name,pins in s["sch"]["netlist"]["nets"].items():
        rows=[p for p in pins if p["designator"] not in remove]
        if rows:
            result[name]=rows
    return canon(result)


def original_match(base,state,ref):
    try:
        return terminals(base,ref)==terminals(state,ref)
    except (ValueError,KeyError):
        return False


def absent(s,ref):
    return all(not any(t["designator"]==ref for t in rows) for rows in
               (s["sch"]["components"],s["pcb"]["components"],s["sch"]["netlist"]["rows"]))


def check_trial(job,alternate=False):
    if alternate:
        from plane_trial import extension
        predict=lambda view:extension(job,view)
    else:
        predict=decide
    trial=native.isolate(job/("extension" if alternate else "candidate"))
    challenge=load(job/"fixture.json")
    data,digest=native.source(native.LcedaCli(tmp=job/"cli"),challenge["index"])
    need(challenge["original"]==sha(data) and challenge["archive"]==digest,"source drift")
    need(challenge["sessionsClosed"],"session proof")
    read_copy(job,challenge["confirmed"])
    fault=read_copy(job,challenge["input"])
    need(load(job/"input.json")==challenge["input"],"different fault input")
    labels=set(challenge["refs"])
    injection=load(job/"injection.json")
    original,cut=injection["original"],injection["missing"]
    confirmed=load(job/"confirmed.json")
    need(labels and all(absent(x,t) for x in [cut,confirmed] for t in labels),"not deleted")
    expected=sum(tagged(original["pcb"]["components"],r)["padCount"] for r in labels)
    same_fault(cut,confirmed)
    for state in (cut,confirmed):
        need(len(state["pcb"]["pads"])+expected==len(original["pcb"]["pads"]),"wrong pad delta")
        need(nets(state)==nets(original,labels),"unselected net changed during injection")
        protect(masked(original,labels),masked(state,labels),set())
    view=load(trial/"view.json")
    proposal=load(trial/"decision.json")
    need(view==project(confirmed) and proposal==predict(view),"inconsistent decision")
    policy=load(trial/"policy.json")
    need(policy["release"] is False,"unsafe promotion")
    chosen={a["ref"] for a in proposal["actions"]}
    stages=[original,cut,confirmed]
    verified=set()
    restored=False
    clean=True
    if chosen:
        receipt=load(trial/"write.json")
        need(receipt["sessionsClosed"] and receipt["submitted"]==len(chosen)
             and receipt["inputHash"]==sha(fault),"write receipt")
        read_copy(trial,receipt["file"])
        response=load(trial/"edited.json")
        if "prior" in response:
            read_copy(trial,response["prior"])
            first=load(trial/"created.json")
            need(not first.get("failure") and first["placed"]==response["placed"],"staging")
            try:
                protect(confirmed,first["after"],chosen)
            except ValueError:
                clean=False
        stages.extend([response["after"],load(trial/"reopened.json")])
        need(load(trial/"followup.json")==decide(project(stages[-1])),"residual")
        for s in stages[-2:]:
            try:
                protect(confirmed,s,chosen)
                need(canon(drc(s))==canon(drc(confirmed)) and checks(s)[1]<=checks(confirmed)[1],
                     "unexpected native issue")
                need(nets(s)==nets(original,labels-chosen),"different pin network")
                need(all(absent(s,r) for r in labels-chosen),"unselected branch written")
            except ValueError:
                clean=False
        if (clean and policy["kept"] and safe_to_keep(job,trial) and chosen<=labels
                and not response.get("failure") and set(response["placed"])==chosen
                and set(response["created"])==chosen and response["fills"]>0):
            for r in chosen:
                a,b=stages[-2:]
                if (all(original_match(original,s,r) for s in (a,b))
                     and tagged(a["attrs"],r)["uniqueId"]==tagged(b["attrs"],r)["uniqueId"]
                     and all(
                     tagged(a[t]["components"],r)["primitiveId"]==tagged(b[t]["components"],r)["primitiveId"]
                     for t in ("sch","pcb"))):
                    verified.add(r)
    else:
        need(policy["outcome"]=="no_proposal" and not (trial/"write.json").exists(),"false abstention")
    for d in ((trial,) if alternate else (trial,job/"rejected")):
        if (d/"recovery.json").exists():
            mark=load(d/"recovery.json")
            need(mark["sessionsClosed"] and mark["beforeOpen"]==sha(fault),"recovery hash")
            read_copy(d,mark["file"])
            same_fault(confirmed,mark["state"])
            need(predict(project(mark["state"]))==proposal,"recovery view")
            if d!=trial:
                need(checks(load(trial/"created.json")["after"])[0]>checks(confirmed)[0],
                     "unproven failed checkpoint")
                read_copy(trial,receipt["file"])
            restored=True
    rows=[]
    for ref in sorted(labels):
        original_part=tagged(original["sch"]["components"],ref)
        match=lambda p: p["componentName"]==original_part["componentName"] and p["footprint"]==original_part["footprint"] and p["value"]==original_part["value"]
        rows.append(dict(kind=ref[0],pins=len(original_part["pins"]),
                         remainingPeers=sum(match(x) for x in confirmed["sch"]["components"]),
                         numberingHint=ref in gaps(view),proposed=ref in chosen,verified=ref in verified))
    return dict(faults=rows,groupResolved=verified==labels,policy=policy["outcome"],
                unexpectedProposals=len(chosen-labels),recoveryConfirmed=restored,
                injectedAndReopened=True,stagedAndReopened=len(stages)==5,
                unselectedAndChecks=clean,archiveAndInputUnchanged=True,sessionsClosed=True,
                components=[[len(s[k]["components"]) for k in ("sch","pcb")] for s in stages],
                trackSegments=[len(s["pcb"]["lines"]) for s in stages],
                pads=[len(s["pcb"]["pads"]) for s in stages],
                drc=[checks(s)[0] for s in stages],erc=[checks(s)[1] for s in stages],
                releaseReady=False)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("jobs",nargs="+")
    a=p.parse_args()
    for item in a.jobs:
        print(json.dumps(check_trial(directory(item))))
