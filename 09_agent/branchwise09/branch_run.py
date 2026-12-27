"""Build and inspect loop attempts without clean copies or edit labels."""
from concurrent.futures import ProcessPoolExecutor
from branch_inputs import check_inputs,check,obj,save,sha,read
from branch_flow import stamp
from run_pair import snapshots
from limit_driver import verify,checklock,repair_lock,final_snapshot
from limit_calls import one,send
from role_driver import project
import chain
import pair_run as baseline
import device_panel as branch_gate
from joint_scan import gate


def propose(root,key):
    folder=root/"loops"/key
    status=folder/"branch.json"
    if status.exists():
        return
    baseline.propose(root,key)
    upstream=obj(folder/"staged.json")
    original=obj(root/"revised"/key/"staged.json")["new"]
    data=read(root/"inbox"/key)
    record=branch_gate.prepare(data,original,upstream,folder,root/"loop-physics")
    requests=dict(upstream["requests"])
    if record["fresh"]:
        request=project(folder/"examined",folder/"reviewC")
        requests["C"]=dict(request,ticket=sha((key+"/C").encode())[:24])
    save(status,dict(record,requests=requests,priorHash=upstream["priorHash"]))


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
        check(obj(root/"loops"/k/"branch.json")["priorHash"]==sha(marker.read_bytes()),"prior drift")
    stamp(root)
    checklock(root,True)
    save(root/"prepared.json",preparation_snapshot(root))


def requests(root):
    check(obj(root/"prepared.json")==preparation_snapshot(root),"attempts changed")
    result={}
    for key in check_inputs(root)["jobs"]:
        folder=root/"loops"/key
        status=obj(folder/"branch.json")
        for arm,row in status["requests"].items():
            raw=(folder/("review"+arm)).read_bytes()
            ticket=row["ticket"]
            check(ticket not in result and sha(raw)==row["digest"],"changed request")
            result[ticket]=raw
    return result


def send_new(root,cap):
    check(0<=cap<=864,"cap")
    tasks=requests(root)
    remaining=sum(not (root/"loop-receipts"/(k+".json")).is_file() for k in tasks)
    check(cap>=remaining or not cap,"use a complete budget")
    ids=sorted(tasks)
    for i in range(0,max(1,len(ids)),288):
        batch={k:tasks[k] for k in ids[i:i+288]}
        n=sum(not (root/"loop-receipts"/(k+".json")).is_file() for k in batch)
        send(root,batch,"loop",n if cap else 0)


def adjudicate(root,key,jobs):
    folder=root/"loops"/key
    upstream=obj(folder/"staged.json")
    status=obj(folder/"branch.json")
    a=baseline.adjudicate(root,key,upstream,jobs)
    original=obj(root/"decisions"/(key+".json"))["decisions"]["new"]
    fresh=None
    if status["fresh"]:
        req=status["requests"]["C"]
        ticket=req["ticket"]
        receipt=one(root/"loop-receipts"/(ticket+".json"),jobs[ticket],False)
        raw,details=chain.inspection(read(folder/"examined"))
        check(raw==jobs[ticket] and details==req["screen"],"changed independent audit")
        fresh=chain.verdict(details,receipt["answer"])
    source=read(root/"inbox"/key)
    final=branch_gate.decide(source,folder,original,upstream,status,a,fresh)
    check(final["A"]==a["C"] and final["B"]==bool(final["A"] and not status["guards"]),"veto drift")
    return final


def finish(root):
    check(obj(root/"sealed.json")==final_snapshot(root),"prior decisions changed")
    jobs=requests(root)
    for ext in ("started","json"):
        check({p.stem for p in (root/"loop-receipts").glob("*."+ext)}==set(jobs),"unresolved receipt")
    out=root/"loop-verdicts"
    out.mkdir(exist_ok=True)
    for key in verify(root):
        folder=root/"loops"/key
        verdict=adjudicate(root,key,jobs)
        for mode in "ABC":
            if verdict[mode]:
                target=read(folder/("examined" if mode=="C" else "extended"))
                (out/key).mkdir(exist_ok=True)
                path=out/key/mode
                if not path.exists():
                    gate.snapshot(path,target)
                check(read(path)==target,"promotion drift")
        dest=out/(key+".json")
        if not dest.exists():
            save(dest,verdict)
        check(obj(dest)==verdict,"decision drift")
    check(obj(root/"prepared.json")==preparation_snapshot(root),"preview drift")
