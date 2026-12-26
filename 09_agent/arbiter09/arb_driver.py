"""Paired frozen trial. Network commands separate from repair and SPICE processes."""
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path
import argparse
import time
import shutil

from arb_calls import jobs, obj, check, one, sol
from arb_inputs import HERE, read, save, sha, payload, analyze
import blindwide
from role_driver import project, received, final_snapshot
from run_pair import snapshots
import nominal_engine as eng
import chain
import intent_engine as design


def stamp():
    names=("arb_driver.py","arb_score.py","blindwide.py","unseen.py","policy.md")
    return {k:sha((HERE/k).read_bytes().replace(b"\r\n",b"\n")) for k in names}


def repair_lock(root,create=False):
    names=("unseen.py","counter.py","arbitrate.py")
    digest={k:sha((HERE/k).read_bytes().replace(b"\r\n",b"\n")) for k in names}
    lock=root/"repair.json"
    if create and not lock.exists():
        save(lock,digest)
    check(obj(lock)==digest,"repair code changed")
    return digest


def verify(root):
    plan=obj(root/"revision.json")
    check(plan==dict(code=stamp(),first=sha((root/"freeze.json").read_bytes())),"algorithm drift")
    return jobs(root)


def prepare(root,key):
    path=root/"inbox"/key
    data=read(path)
    raw=(root/"first-requests"/key).read_bytes()
    check(raw==payload(analyze(data)[0]),"input projection")
    first=received(root,key,"first",raw)
    folder=root/"working"/key
    folder.mkdir()
    items={"probe":project(path,folder/"probe")}
    ctx=eng.context(data,first)
    for stage,raw in (("masked",eng.prompt(ctx)),("options",design.alternative_prompt(design.expand(ctx)))):
        if raw:
            check(len(raw)<50000,"masked payload")
            (folder/stage).write_bytes(raw)
            items[stage]=dict(digest=sha(raw))
    for name,raw in blindwide.chunks(ctx).items():
        (folder/name).write_bytes(raw)
        items[name]=dict(digest=sha(raw))
    save(folder/"staged.json",dict(requests=items))
    return key


def rebuild(root,key):
    data=read(root/"inbox"/key)
    first=received(root,key,"first",(root/"first-requests"/key).read_bytes())
    folder=root/"working"/key
    ctx=eng.context(data,first)
    def get(name,expected):
        if expected is None:
            return None
        check((folder/name).read_bytes()==expected,"blind input drift")
        return received(root,key,name,expected)
    guess=get("masked",eng.prompt(ctx))
    alt=get("options",design.alternative_prompt(design.expand(ctx)))
    wide,batches=blindwide.responses(ctx,get)
    out=root/"revised"/key
    out.mkdir()
    from copy import deepcopy
    import joint_scan
    import counter
    independent=received(root,key,"probe",(folder/"probe").read_bytes())
    old=joint_scan.stage(data,first,guess,alt,independent,out/"control",root/"legacy-physics",deepcopy(ctx))
    trial=out/"updated"
    trial.mkdir()
    new=counter.stage(data,first,guess,alt,independent,trial/"candidate",root/"physics",ctx,wide)
    new["batches"]=batches
    if new["candidate"]:
        shutil.copytree(trial/"candidate",out/"candidate")
        check(read(out/"candidate")==read(trial/"candidate"),"audit copy changed")
    requests={}
    if old["candidate"]:
        requests["audit"]=project(out/"control",out/"audit")
    repeat=False
    if new["candidate"]:
        if old["candidate"] and read(out/"control")==read(out/"candidate"):
            repeat=True
        else:
            post=project(out/"candidate",out/"post")
            if ("audit" in requests and (out/"audit").read_bytes()==(out/"post").read_bytes()
                    and requests["audit"]["screen"]==post["screen"]):
                repeat=True
            else:
                requests["post"]=post
    save(out/"staged.json",dict(old=old,new=new,requests=requests,shared=repeat))
    return key


def operate(root,second):
    if not second and not (root/"revision.json").exists():
        save(root/"revision.json",dict(code=stamp(),first=sha((root/"freeze.json").read_bytes())))
    keys=verify(root)
    if second:
        repair_lock(root,True)
    name="revised" if second else "working"
    (root/name).mkdir(exist_ok=True)
    todo={k for k in keys if not (root/name/k/"staged.json").exists()}
    end=time.monotonic()+2400
    n=0
    with ProcessPoolExecutor(max_workers=6) as pool:
        busy={}
        while todo or busy:
            for key in sorted(todo):
                def stable(p):
                    return p.is_file() and time.time()-p.stat().st_mtime>1
                if second:
                    a=root/"working"/key
                    ready=stable(a/"staged.json") and all(not (a/s).exists() or
                        stable(root/(s+"-receipts")/(key+".json")) for s in obj(a/"staged.json")["requests"])
                else:
                    ready=stable(root/"first-receipts"/(key+".json"))
                if ready:
                    busy[key]=pool.submit(rebuild if second else prepare,root,key)
                    todo.remove(key)
            for key,task in list(busy.items()):
                if task.done():
                    check(task.result()==key,"worker key drift")
                    del busy[key]
                    n+=1
                    if n%20==0:
                        print(name,n,flush=True)
            check(time.monotonic()<end,"timeout preparing")
            time.sleep(.35)
    check(verify(root)==keys,"code or input drift")
    if second:
        repair_lock(root)
    save(root/(name+".json"),snapshot(root,second))


def snapshot(root,second):
    if not second:
        return snapshots(root,["working","first-receipts"])
    names=["revised","masked-receipts","options-receipts","probe-receipts"]
    return snapshots(root,names+sorted(x.name for x in root.glob("board*-receipts")))


def checklock(root,second):
    check(obj(root/("revised.json" if second else "working.json"))==snapshot(root,second),"staging drift")


def dispatch(root,second,cap):
    keys=verify(root)
    check(0<cap<=len(keys)*(2 if second else 7),"budget cap")
    todo=set(keys)
    completed=[]
    parent="revised" if second else "working"
    end=time.monotonic()+2700
    with ThreadPoolExecutor(max_workers=11) as pool:
        busy={}
        while todo or busy:
            for key in sorted(todo):
                if len(busy)>=30:
                    break
                folder=root/parent/key
                index=folder/"staged.json"
                if not index.exists() or time.time()-index.stat().st_mtime<1:
                    continue
                for name,row in sorted(obj(index)["requests"].items()):
                    check(name in (("audit","post") if second else ("probe","options","masked","board00","board01","board02","board03")),"stage")
                    raw=(folder/name).read_bytes()
                    check(sha(raw)==row["digest"] and 0<len(raw)<50000,"request changed")
                    path=root/(name+"-receipts")/(key+".json")
                    check(path.exists() or not path.with_suffix(".started").exists(),"unresolved send")
                    check(len(completed)+len(busy)<cap,"billing limit")
                    busy[pool.submit(one,path,raw,True)]=key
                todo.remove(key)
            for task in list(busy):
                if task.done():
                    try:
                        completed.append(task.result()["usage"])
                    except Exception as err:
                        print("request interrupted",busy[task],type(err).__name__,flush=True)
                        raise
                    del busy[task]
                    if len(completed)%30==0:
                        print("verified",sol.cost(completed),flush=True)
            check(time.monotonic()<end,"request timeout")
            time.sleep(.4)
    print(parent,sol.cost(completed),flush=True)


def seal(root):
    keys=verify(root)
    for second in (False,True):
        checklock(root,second)
    repair_lock(root)
    out=root/"decisions"
    out.mkdir()
    def conclude(key):
        a,b=root/"working"/key,root/"revised"/key
        old,new=obj(a/"staged.json"),obj(b/"staged.json")
        reviews={}
        for path,stage in ((a,old),(b,new)):
            for name,req in stage["requests"].items():
                answer=received(root,key,name,(path/name).read_bytes())
                if name in ("probe","audit","post"):
                    reviews[name]=chain.verdict(req["screen"],answer)
        from arbitrate import arbitrate
        decisions={}
        for mode,stage,source,review in (("old",new["old"],b/"control","audit"),
              ("new",new["new"],b/"candidate","audit" if new["shared"] else "post")):
            accepted,reason=chain.release(stage,reviews.get(review))
            raw=accepted
            dissent=[]
            if mode=="new" and stage["candidate"]:
                reply=received(root,key,review,(b/review).read_bytes())
                accepted,reason,dissent=arbitrate(read(source),stage,new["requests"][review]["screen"],
                                                  reply,raw,reason)
            decisions[mode]=dict(accepted=accepted,reason=reason,review=review,raw=raw,dissent=dissent)
            if accepted:
                dest=out/key/mode
                dest.mkdir(parents=True)
                for ext in ("sch","brd"):
                    name="board."+ext
                    shutil.copyfile(source/name,dest/name)
                check(read(dest)==read(source),"changed copy")
        save(out/(key+".json"),dict(reviews=reviews,decisions=decisions))
    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(conclude,keys))
    save(root/"sealed.json",final_snapshot(root))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument("stage",choices=["plan","ask","rebuild","post","seal","grade"])
    p.add_argument("root",type=Path)
    p.add_argument("--cap",type=int,default=0)
    args=p.parse_args()
    if args.stage in ("ask","post"):
        dispatch(args.root,args.stage=="post",args.cap)
    elif args.cap:
        p.error("cap applies to network steps only")
    elif args.stage in ("plan","rebuild"):
        operate(args.root,args.stage=="rebuild")
    elif args.stage=="seal":
        seal(args.root)
    else:
        from arb_score import grade
        grade(args.root)
