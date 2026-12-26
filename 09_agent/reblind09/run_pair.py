"""Frozen generation, disk read-back, independent audit and final sealing."""
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path
import time
import argparse
import shutil
import os
import json
import re

from first import jobs, obj, check, one, sol
from prepare_new import HERE, sha, save, payload, read
from chain import create, inspection, verdict, release, publish, analyze


def stamp():
    names=("geo_rebuild.py","chain.py","equivalence.py","run_pair.py","grade_new.py","policy.md")
    return {n:sha((HERE/n).read_bytes().replace(b"\r\n",b"\n")) for n in names}


def snapshots(root,directories):
    return {p.relative_to(root).as_posix():sha(p.read_bytes()) for d in directories
            for p in sorted((root/d).rglob("*")) if p.is_file()}


def route(root,key):
    sample=root/"inbox"/key
    broken=read(sample)
    prior=(root/"first-requests"/key).read_bytes()
    check(payload(analyze(broken)[0])==prior,"input projection changed")
    response=one(root/"first-receipts"/(key+".json"),prior,False)
    state=root/"working"/key
    state.mkdir()
    old=publish(broken,response["answer"],state/"base")
    staged=create(broken,response["answer"],state/"candidate")
    # Independently derive each review request from the corresponding files.
    # Both jobs use identical messages and fresh accounts of connectivity.
    observations={}
    for stage,path in (("probe",sample),("audit",state/"candidate")):
        if stage=="audit" and not staged["candidate"]:
            continue
        raw,screen=inspection(read(path))
        with (state/stage).open("xb") as f:
            f.write(raw)
        observations[stage]=dict(digest=sha(raw),screen=screen)
    save(state/"staged.json",dict(proposal=staged,observations=observations))
    return key


def plan(root):
    code=stamp()
    inputs=jobs(root)
    save(root/"revision.json",dict(code=code,first=sha((root/"freeze.json").read_bytes())))
    (root/"working").mkdir()
    todo=set(inputs)
    deadline=time.monotonic()+1800
    done=0
    with ProcessPoolExecutor(max_workers=4) as pool:
        active={}
        while todo or active:
            for key in sorted(todo):
                p=root/"first-receipts"/(key+".json")
                if p.exists() and time.time()-p.stat().st_mtime>1:
                    active[key]=pool.submit(route,root,key)
                    todo.remove(key)
            for key,task in list(active.items()):
                if task.done():
                    check(task.result()==key,"crossed cases")
                    done+=1
                    del active[key]
                    if done%16==0:
                        print("staged",done,flush=True)
            check(time.monotonic()<deadline,"stage timeout")
            time.sleep(.5)
    check(stamp()==code and jobs(root)==inputs,"plan drift")
    save(root/"staged_index.json",snapshots(root,["first-receipts","working"]))


def fetch(root,key,stage):
    return (root/"working"/key/stage).read_bytes()


def follow(root,limit):
    keys=jobs(root)
    check(0<limit<=2*len(keys)<=360,"call cap")
    check(obj(root/"revision.json")["code"]==stamp(),"changed second phase")
    # The key is never passed to the offline proposal or scoring workers.
    todo=set(keys)
    done=[]
    deadline=time.monotonic()+2400
    with ThreadPoolExecutor(max_workers=6) as pool:
        active={}
        while todo or active:
            for key in sorted(todo):
                p=root/"working"/key/"staged.json"
                if not p.is_file() or time.time()-p.stat().st_mtime<1:
                    continue
                for stage,row in obj(p)["observations"].items():
                    check(stage in ("probe","audit"),"bad stage")
                    request=fetch(root,key,stage)
                    check(sha(request)==row["digest"] and len(request)<50000,"changed audit request")
                    receipt=root/(stage+"-receipts")/(key+".json")
                    if not receipt.exists():
                        check(not receipt.with_suffix(".started").exists(),"unresolved request")
                    check(len(active)+len(done)<limit,"budget exhausted")
                    active[key,stage]=pool.submit(one,receipt,request,True)
                todo.remove(key)
            for name,task in list(active.items()):
                if task.done():
                    done.append(task.result()["usage"])
                    del active[name]
                    if len(done)%20==0:
                        print("review",sol.cost(done),flush=True)
            check(time.monotonic()<deadline,"review timeout")
            time.sleep(.4)
    print("all reviews",sol.cost(done),flush=True)


def seal(root):
    inputs=jobs(root)
    check(obj(root/"revision.json")==dict(code=stamp(),first=sha((root/"freeze.json").read_bytes())),"drift")
    check(obj(root/"staged_index.json")==snapshots(root,["first-receipts","working"]),"staged drift")
    out=root/"decisions"
    out.mkdir()
    for key in inputs:
        folder=root/"working"/key
        staged=obj(folder/"staged.json")
        report={}
        for stage,row in staged["observations"].items():
            receipt=one(root/(stage+"-receipts")/(key+".json"),fetch(root,key,stage),False)
            report[stage]=verdict(row["screen"],receipt["answer"])
        passed,why=release(staged["proposal"],report.get("audit"))
        if passed:
            target=out/key
            target.mkdir()
            for ext in ("sch","brd"):
                fname="board."+ext
                shutil.copyfile(folder/"candidate"/fname,target/fname)
            check(read(target)==read(folder/"candidate"),"copy changed")
        save(out/(key+".json"),dict(reviews=report,accepted=passed,reason=why))
    save(root/"predictions.json",snapshots(root,["decisions","audit-receipts","probe-receipts"]))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument("stage",choices=["plan","review","seal","grade"])
    p.add_argument("root",type=Path)
    p.add_argument("--send-at-most",type=int,default=0)
    args=p.parse_args()
    if args.stage!="review" and args.send_at_most:
        p.error("budget applicable only to review")
    if args.stage=="plan":
        plan(args.root)
    elif args.stage=="review":
        follow(args.root,args.send_at_most)
    elif args.stage=="seal":
        seal(args.root)
    else:
        from grade_new import grade
        grade(args.root)
