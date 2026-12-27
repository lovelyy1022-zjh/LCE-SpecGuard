"""Build and inspect loop attempts without clean copies or edit labels."""
from concurrent.futures import ProcessPoolExecutor
from pair_inputs import check_inputs,check,obj,save,sha,read
from pair_flow import stamp
from run_pair import snapshots
from limit_driver import verify,checklock,repair_lock,final_snapshot
from limit_calls import one,send
from role_driver import project
import chain
import cycle
import coupled
import cf_audit


def propose(root,key):
    prior=root/"revised"/key/"updated"
    folder=root/"loops"/key
    status=folder/"staged.json"
    if status.exists():
        return
    folder.mkdir()
    data=read(root/"inbox"/key)
    marker=prior.parent/"staged.json"
    checksum=sha(marker.read_bytes())
    original=obj(marker)["new"]
    attempt=cycle.solve(data,original,prior,folder,root/"loop-physics")
    second=coupled.solve(data,original,attempt,folder,root/"loop-physics")
    cf=cf_audit.inspect(data,read(folder/"extended")) if second["preview"] else None
    requests={}
    for arm,plan,name in (("A",attempt,"retained"),("B",second,"extended")):
        if plan["proposal"] and not plan["same"]:
            if arm=="B" and second["reuse"]:
                check("A" in requests,"reuse of unopened proposal")
                continue
            check(not plan["barriers"],"proposal blocked")
            target=folder/name
            requests[arm]=dict(project(target,folder/("review"+arm)),ticket=sha((key+"/"+arm).encode())[:24])
    check(checksum==sha(marker.read_bytes()),"prior changed during replay")
    save(status,dict(A=attempt,B=second,audit=cf,requests=requests,priorHash=checksum))


def preparation_snapshot(root):
    return snapshots(root,["loops","loop-physics"])


def prepare(root):
    keys=verify(root)
    repair_lock(root)
    import time
    checklock(root,False)
    (root/"loops").mkdir(exist_ok=True)
    remaining=set(keys)
    jobs={}
    end=time.monotonic()+2700
    complete=0
    with ProcessPoolExecutor(max_workers=4) as pool:
        while remaining or jobs or not (root/"revised.json").exists():
            for k in sorted(remaining):
                if len(jobs)>=10:
                    break
                marker=root/"revised"/k/"staged.json"
                if marker.is_file() and time.time()-marker.stat().st_mtime>5 and marker.stat().st_size:
                    jobs[k]=pool.submit(propose,root,k)
                    remaining.remove(k)
            for k,f in list(jobs.items()):
                if f.done():
                    f.result()
                    del jobs[k]
                    complete+=1
                    if complete%24==0:
                        print("offline copies",complete,flush=True)
            check(time.monotonic()<end,"assembly timeout")
            time.sleep(1)
    for k in keys:
        marker=root/"revised"/k/"staged.json"
        check(obj(root/"loops"/k/"staged.json")["priorHash"]==sha(marker.read_bytes()),"prior drift")
    stamp(root)
    checklock(root,True)
    save(root/"prepared.json",preparation_snapshot(root))


def requests(root):
    check(obj(root/"prepared.json")==preparation_snapshot(root),"attempts changed")
    result={}
    for key in check_inputs(root)["jobs"]:
        folder=root/"loops"/key
        status=obj(folder/"staged.json")
        for arm,row in status["requests"].items():
            raw=(folder/("review"+arm)).read_bytes()
            ticket=row["ticket"]
            check(ticket not in result and sha(raw)==row["digest"],"changed request")
            result[ticket]=raw
    return result


def send_new(root,cap):
    check(0<=cap<=576,"cap")
    tasks=requests(root)
    remaining=sum(not (root/"loop-receipts"/(k+".json")).is_file() for k in tasks)
    check(cap>=remaining or not cap,"use a complete budget")
    ids=sorted(tasks)
    for i in range(0,max(1,len(ids)),288):
        batch={k:tasks[k] for k in ids[i:i+288]}
        n=sum(not (root/"loop-receipts"/(k+".json")).is_file() for k in batch)
        send(root,batch,"loop",n if cap else 0)


def adjudicate(root,key,status,jobs):
    folder=root/"loops"/key
    original=obj(root/"decisions"/(key+".json"))["decisions"]["new"]
    result={}
    reviews={}
    for arm,path in (("A",folder/"retained"),("B",folder/"extended")):
        plan=status[arm]
        if plan["same"]:
            check(read(path)==read(root/"revised"/key/"candidate"),"prior snapshot changed")
            accepted=original["accepted"] and not plan["guards"]
        elif arm=="B" and plan["reuse"]:
            check(read(path)==read(folder/"retained"),"review drift")
            accepted=result["A"]
        elif arm in status["requests"]:
            req=status["requests"][arm]
            ticket=req["ticket"]
            receipt=one(root/"loop-receipts"/(ticket+".json"),jobs[ticket],False)
            raw,details=chain.inspection(read(path))
            check(raw==jobs[ticket] and details==req["screen"],"non-blind screen")
            reviews[arm]=chain.verdict(details,receipt["answer"])
            accepted=not reviews[arm]["stop"]
        else:
            accepted=False
        result[arm]=bool(accepted and not plan["barriers"])
        check(not result[arm] or plan["proposal"],"unoffered candidate")
    if result["B"]:
        report=cf_audit.inspect(read(root/"inbox"/key),read(folder/"extended"))
        check(report==status["audit"],"counterfactual drift")
    result["C"]=bool(result["B"] and not status["audit"]["veto"])
    return dict(result,reviews=reviews)


def finish(root):
    from joint_scan import gate
    check(obj(root/"sealed.json")==final_snapshot(root),"prior decisions changed")
    jobs=requests(root)
    for ext in ("started","json"):
        check({p.stem for p in (root/"loop-receipts").glob("*."+ext)}==set(jobs),"unresolved receipt")
    out=root/"loop-verdicts"
    out.mkdir()
    for key in verify(root):
        folder=root/"loops"/key
        status=obj(folder/"staged.json")
        verdict=adjudicate(root,key,status,jobs)
        for mode in "ABC":
            if verdict[mode]:
                target=read(folder/("retained" if mode=="A" else "extended"))
                (out/key).mkdir(exist_ok=True)
                check(gate.snapshot(out/key/mode,target)==target,"promotion drift")
        save(out/(key+".json"),verdict)
    check(obj(root/"prepared.json")==preparation_snapshot(root),"preview drift")
