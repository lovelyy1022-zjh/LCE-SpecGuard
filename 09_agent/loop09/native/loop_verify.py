"""Recompute blind proposals and compare persisted actions to untouched source snapshots."""
import argparse
import json

from loop_inject import directory,loop,need,load,sha,read_copy,source,HERE,records
from loop_run import seed,read,seal
from loop_gate import scan,project,confirm,stable,same_readback,checks,objections
from dual_grade import same_fault,tagged
from limit_verify import transient_ids


def original(job):
    f=load(job/"fixture.json")
    case=f["case"]
    need(sha(source(case))==f["original"] and f["sessionsClosed"],"source digest")
    need(load(job/"input.json")==f["input"],"detached input")
    for key in ("input","confirmed"):
        read_copy(job,f[key])
    inj=load(job/"injection.json")
    clean=inj["original"]
    opened=load(job/"confirmed.json")
    saved,temporary=transient_ids(inj["missing"],opened)
    rounded=same_readback(saved,opened)
    expected=clean
    changed=set()
    for op in inj["changes"]:
        key=(op["ref"],op["pin"])
        need(key not in changed and op["old"] and op["old"]!=op["new"],"invalid edit")
        expected=project(expected,op,True)
        changed.add(key)
    stable(expected,opened)
    report=scan(opened)
    labels={(x["ref"],x["pin"],x["new"],x["old"]) for x in inj["changes"]}
    proposed={(x["ref"],x["pin"],x["old"],x["new"]) for x in report["actions"]}
    control=scan(clean)
    row=dict(source=case,scope="net",mode=f["mode"],layout=inj["layout"],
             pins=report["linked"],components=len(clean["pcb"]["components"]),
             pads=len(clean["pcb"]["pads"]),tracks=len(clean["pcb"]["lines"]),
             sites=len(labels),miswired=sum(bool(x["new"]) for x in inj["changes"]),
             exact=len(proposed&labels),extra=len(proposed-labels),control=len(control["actions"]),
             blockedBefore=control["blocked"],blockedAfter=report["blocked"],
             temporaryIds=len(temporary),roundedMarker=rounded,
             checksOriginal=checks(clean),checksInjected=checks(opened))
    return clean,opened,row,inj["changes"]


def verify_objections(state,labels):
    """Independent reverse lookup, outside the actuator. Do not infer the alias as safe."""
    for ref,pin,expected,actual in labels:
        names=[net for net,rows in state["sch"]["netlist"]["nets"].items() for row in rows
               if row["designator"]==ref and str(row["pinNumber"])==pin]
        pads=tagged(state["pcb"]["components"],ref)["pads"]
        live=[p["net"] for p in pads if str(p["padNumber"])==pin]
        need(names==[expected] and live==[actual] and actual!=expected,"changed objection")


def verify(job,probe=False,isolated=False):
    clean,opened,row,changes=original(job)
    folder,bound,data,state=seed(job,probe,isolated)
    if isolated:
        need(load(job/"main"/"result.json")["status"]=="held","missing primary rejection")
        labels=objections(state,bound["plan"])
        verify_objections(clean,labels)
        verify_objections(state,labels)
        row["preservedObjections"]=len(labels)
    need(state==opened,"plan mismatch")
    need(load(folder/"bound.json")==bound,"changed checkpoint root")
    result=load(folder/"result.json")
    status=result["status"]
    need(not result["release"] and status in ("candidate","held","restored"),
         "unsafe outcome")
    start=head=seal(bound)
    steps=0
    row.update(status=status,restarts=result["restarted"],probe=probe,recovered=False,
               rollback=False,residuals=[],branchChecks=[])
    if status=="held":
        need(not probe and not isolated and not result["restarted"] and
             not list(folder.glob("edit*.json")) and not (folder/"reopen.json").exists() and
             not (folder/"rollback.json").exists() and
             (bound["plan"]["blocked"] or not 0<len(bound["plan"]["actions"])<=4),"bad hold")
        return row
    while (folder/f"edit{steps+1}.json").exists():
        steps+=1
        plan=scan(state)
        action=plan["actions"][0]
        marker,live,output=read(folder,f"edit{steps}",head)
        need(marker["source"]==sha(data),"wrong stage ancestry")
        same_readback(state,live["before"])
        after=live["after"]
        nxt=confirm(state,after,action)
        head=seal(marker)
        need(load(folder/f"restart{steps}.json")==dict(tip=head,remaining=seal(nxt),exit=75),
             "unconfirmed worker restart")
        # Rebuild each partial result from the pristine snapshot and outstanding labels.
        outstanding=[m for m in changes if (m["ref"],m["pin"],m["new"],m["old"])!=
                     (action["ref"],action["pin"],action["old"],action["new"])]
        need(len(outstanding)+1==len(changes),"unrelated target")
        expected=clean
        for item in outstanding:
            expected=project(expected,item,True)
        stable(expected,after)
        if isolated:
            verify_objections(live["before"],labels)
            verify_objections(after,labels)
        need(len(nxt["actions"])==len(outstanding),"unexplained residual")
        row["residuals"].append(len(outstanding))
        row["branchChecks"].append(checks(after))
        state,data,changes=after,output,outstanding
    need(steps==result["restarted"]==len(list(folder.glob("restart*.json")))==
         len(list(folder.glob("edit*.json"))),"restart count")
    if (folder/"reopen.json").exists():
        marker,final,_=read(folder,"reopen",head)
        need(marker["source"]==sha(data),"wrong terminal file")
        same_readback(state,final)
        head=seal(marker)
        row["checksFinal"]=checks(final)
    need(result["tip"]==head,"wrong tip")
    if status=="candidate":
        need(not changes and steps and not probe and not (folder/"rollback.json").exists()
             and "checksFinal" in row,"missing confirmation")
        same_fault(clean,final)
        stable(clean,final)
        if isolated:
            verify_objections(final,labels)
        row["recovered"]=True
    else:
        marker,rollback,_=read(folder,"rollback",start)
        need(marker["source"]==bound["file"],"wrong rollback file")
        same_fault(opened,rollback)
        stable(opened,rollback)
        need(scan(rollback)==bound["plan"],"changed restored residual")
        if probe:
            need(steps==1 and changes and result["reason"]=="residual" and
                 "checksFinal" in row and scan(final)["actions"],"probe not exercised")
        row.update(rollback=True,reason=result["reason"])
    return row


def trace(job):
    from loop_trace import verify as verify_trace
    record=verify_trace(job)
    key=load(job/"receipt.json")["key"]
    return dict(source=key,scope="trace",status="candidate",recovered=True,probe=False,
                control=0,restarts=0,rollback=False,sites=record["cuts"],exact=record["cuts"],
                extra=0,details=record)


def counts(row):
    if row.get("scope")=="trace":
        p=row["details"]["counts"]
        return p["components"],p["pads"],p["lines"]
    return row["components"],row["pads"],row["tracks"]


def summarize(rows,probe=None,secondary=None):
    need(len({r["source"] for r in rows})==len(rows),"duplicate project")
    pins=[r for r in rows if r["scope"]=="net"]
    old=json.loads((HERE.parents[1]/"limits09"/"native"/"summary.json").read_bytes())
    standalone=json.loads((HERE.parents[1]/"reblind09"/"native"/"summary.json").read_bytes())
    previous={r["design"] for r in old["cases"]}
    need(not (previous & {r["source"] for r in rows}),"already counted project")
    prior={counts(r) for r in old["cases"]}
    for project in standalone["projects"]:
        prior.update(counts(dict(scope="trace",details=d)) for d in project["documents"])
    current={counts(r) for r in rows}
    need(len(current)==len(rows) and not current & prior,"overlap requires manual review")
    sources=records()
    used={r["source"] for r in rows}
    need(len({sources[k]["sha256"] for k in used})==len(rows),"repeated binary")
    if probe:
        need(probe["source"] in used and probe["probe"] and probe["rollback"],"bad control")
    if secondary:
        held=[r for r in rows if r["source"]==secondary["source"] and r["status"]=="held"]
        need(len(held)==1 and secondary["preservedObjections"]==held[0]["blockedBefore"],
             "unmatched secondary trial")
    history=dict(priorDualDocument=len(previous),priorBoardOnly=standalone["sourceProjects"])
    return dict(scope="native development",release=False,history=history,
                combinedProjects=sum(history.values())+len(rows),projects=len(rows),
                sourceRepos=len({sources[k]["repo"] for k in used}),
                otherManifestEntries=sorted(set(sources)-used),
                sites=sum(r["sites"] for r in rows),exact=sum(r["exact"] for r in rows),
                recovered=sum(r["recovered"] for r in rows),
                controlsWithActions=sum(r["control"]>0 for r in rows),
                controlsWithObjections=sum(r.get("blockedBefore",0)>0 for r in rows),
                mainRestarts=sum(r["restarts"] for r in pins),cases=rows,probe=probe,
                postHocIsolation=secondary)


def review(names,probe=None,isolate=None):
    rows=[]
    for name in names:
        if (directory(name)/"receipt.json").exists():
            rows.append(trace(directory(name)))
        else:
            rows.append(verify(directory(name)))
    if probe:
        need(probe in names,"probe outside cohort")
    if isolate:
        need(isolate in names,"isolation outside cohort")
    return summarize(rows,verify(directory(probe),probe=True) if probe else None,
                     verify(directory(isolate),isolated=True) if isolate else None)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("jobs",nargs="+")
    p.add_argument("--probe")
    p.add_argument("--isolate")
    p.add_argument("--verify-summary",action="store_true")
    a=p.parse_args()
    with loop():
        result=review(a.jobs,a.probe,a.isolate)
        if a.verify_summary:
            need(json.loads(json.dumps(result))==json.loads((HERE/"summary.json").read_bytes()),
                 "summary drift")
            print("verified source hashes, native checkpoints, fault scopes and counts")
        else:
            print(json.dumps(result,indent=2))
