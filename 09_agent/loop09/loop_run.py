"""Build and inspect loop attempts without clean copies or edit labels."""
from concurrent.futures import ProcessPoolExecutor
from loop_inputs import check_inputs,check,obj,save,sha,read
from loop_flow import stamp
from run_pair import snapshots
from limit_driver import verify,checklock,repair_lock,final_snapshot
from limit_calls import one,send
from role_driver import project
import chain
import cycle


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
    if attempt["proposal"] and not attempt["same"]:
        check(not attempt["barriers"],"proposal blocked")
        attempt["request"]=project(folder/"retained",folder/"review")
    check(checksum==sha(marker.read_bytes()),"prior changed during replay")
    save(status,dict(attempt,priorHash=checksum))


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
        if "request" in status:
            raw=(folder/"review").read_bytes()
            check(sha(raw)==status["request"]["digest"],"changed request")
            result[key]=raw
    return result


def send_new(root,cap):
    check(0<=cap<=288,"cap")
    jobs=requests(root)
    remaining=sum(not (root/"loop-receipts"/(k+".json")).is_file() for k in jobs)
    check(cap>=remaining or not cap,"use a complete budget")
    send(root,jobs,"loop",remaining if cap else 0)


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
        prior=root/"revised"/key
        plan=obj(folder/"staged.json")
        a=obj(root/"decisions"/(key+".json"))["decisions"]["new"]
        allowed=a["accepted"] and not plan["guards"]
        review=None
        if plan["same"]:
            check(read(folder/"retained")==read(prior/"candidate"),"candidate drift")
            approve=allowed and not plan["barriers"]
        elif key in jobs:
            receipt=one(root/"loop-receipts"/(key+".json"),jobs[key],False)
            raw,details=chain.inspection(read(folder/"retained"))
            check(raw==jobs[key] and details==plan["request"]["screen"],"non-blind screen")
            review=chain.verdict(details,receipt["answer"])
            approve=not (review["stop"] or plan["barriers"])
        else:
            approve=False
        if approve:
            check(plan["proposal"],"unoffered")
        if allowed or approve:
            (out/key).mkdir()
            for mode,path,accept in (("B",prior/"candidate",allowed),("C",folder/"retained",approve)):
                if accept:
                    gate.snapshot(out/key/mode,read(path))
        save(out/(key+".json"),dict(B=allowed,C=approve,review=review))
    check(obj(root/"prepared.json")==preparation_snapshot(root),"preview drift")
