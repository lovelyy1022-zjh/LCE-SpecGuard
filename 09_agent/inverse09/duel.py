"""Paired frozen trial. Network commands separate from repair and SPICE processes."""
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path
import argparse
import time
import shutil

from meter import jobs, obj, check, one, sol
from freeze_inverse import HERE, read, save, sha, payload, analyze
from run_pair import snapshots
import nominal_engine as eng
import chain


def stamp():
    names=("nominal_engine.py","duel.py","measure.py","spicecheck.py","attest.py","policy.md")
    return {k:sha((HERE/k).read_bytes().replace(b"\r\n",b"\n")) for k in names}


def verify(root):
    plan=obj(root/"revision.json")
    check(plan==dict(code=stamp(),first=sha((root/"freeze.json").read_bytes())),"algorithm drift")
    return jobs(root)


def received(root,key,name,raw):
    return one(root/(name+"-receipts")/(key+".json"),raw,False)["answer"]


def project(path,target):
    raw,details=chain.inspection(read(path))
    with target.open("xb") as f:
        f.write(raw)
    return dict(digest=sha(raw),screen=details)


def prepare(root,key):
    path=root/"inbox"/key
    data=read(path)
    raw=(root/"first-requests"/key).read_bytes()
    check(raw==payload(analyze(data)[0]),"input projection")
    first=received(root,key,"first",raw)
    folder=root/"working"/key
    folder.mkdir()
    old=chain.create(data,first,folder/"control")
    items={"probe":project(path,folder/"probe")}
    if old["candidate"]:
        items["audit"]=project(folder/"control",folder/"audit")
    hidden=eng.prompt(eng.context(data,first))
    if hidden:
        (folder/"masked").write_bytes(hidden)
        items["masked"]=dict(digest=sha(hidden))
    save(folder/"staged.json",dict(old=old,requests=items))
    return key


def rebuild(root,key):
    data=read(root/"inbox"/key)
    first=received(root,key,"first",(root/"first-requests"/key).read_bytes())
    folder=root/"working"/key
    ctx=eng.context(data,first)
    hidden=eng.prompt(ctx)
    guess=None
    if hidden:
        check((folder/"masked").read_bytes()==hidden,"mask changed")
        guess=received(root,key,"masked",hidden)
    out=root/"revised"/key
    out.mkdir()
    new=eng.stage(data,first,guess,out/"candidate",root/"physics",ctx)
    requests={}
    repeat=False
    if new["candidate"]:
        post=project(out/"candidate",out/"post")
        if (folder/"audit").exists() and (folder/"audit").read_bytes()==(out/"post").read_bytes():
            check(obj(folder/"staged.json")["requests"]["audit"]["screen"]==post["screen"],"gate mismatch")
            repeat=True
        else:
            requests["post"]=post
    save(out/"staged.json",dict(new=new,requests=requests,shared=repeat))
    return key


def operate(root,second):
    if not second and not (root/"revision.json").exists():
        save(root/"revision.json",dict(code=stamp(),first=sha((root/"freeze.json").read_bytes())))
    keys=verify(root)
    if second:
        checklock(root,False)
    name="revised" if second else "working"
    (root/name).mkdir(exist_ok=True)
    todo={k for k in keys if not (root/name/k/"staged.json").exists()}
    end=time.monotonic()+2400
    n=0
    with ProcessPoolExecutor(max_workers=6) as pool:
        busy={}
        while todo or busy:
            for key in sorted(todo):
                if second and not (root/"working"/key/"masked").is_file():
                    ready=True
                else:
                    rec=root/("masked-receipts" if second else "first-receipts")/(key+".json")
                    ready=rec.is_file() and time.time()-rec.stat().st_mtime>1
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
    save(root/(name+".json"),snapshot(root,second))


def snapshot(root,second):
    return snapshots(root,["revised","masked-receipts"] if second else ["working","first-receipts"])


def checklock(root,second):
    check(obj(root/("revised.json" if second else "working.json"))==snapshot(root,second),"staging drift")


def dispatch(root,second,cap):
    keys=verify(root)
    check(0<cap<=len(keys)*(1 if second else 3),"budget cap")
    todo=set(keys)
    completed=[]
    parent="revised" if second else "working"
    end=time.monotonic()+2700
    with ThreadPoolExecutor(max_workers=8) as pool:
        busy={}
        while todo or busy:
            for key in sorted(todo):
                folder=root/parent/key
                index=folder/"staged.json"
                if not index.exists() or time.time()-index.stat().st_mtime<1:
                    continue
                for name,row in sorted(obj(index)["requests"].items()):
                    check(name in (("post",) if second else ("probe","audit","masked")),"stage")
                    raw=(folder/name).read_bytes()
                    check(sha(raw)==row["digest"] and 0<len(raw)<50000,"request changed")
                    path=root/(name+"-receipts")/(key+".json")
                    check(path.exists() or not path.with_suffix(".started").exists(),"unresolved send")
                    check(len(completed)+len(busy)<cap,"billing limit")
                    busy[pool.submit(one,path,raw,True)]=key
                todo.remove(key)
            for task in list(busy):
                if task.done():
                    completed.append(task.result()["usage"])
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
    out=root/"decisions"
    out.mkdir()
    for key in keys:
        a,b=root/"working"/key,root/"revised"/key
        old,new=obj(a/"staged.json"),obj(b/"staged.json")
        reviews={}
        for path,stage in ((a,old),(b,new)):
            for name,req in stage["requests"].items():
                answer=received(root,key,name,(path/name).read_bytes())
                if name!="masked":
                    reviews[name]=chain.verdict(req["screen"],answer)
        decisions={}
        for mode,stage,source,review in (("old",old["old"],a/"control","audit"),
              ("new",new["new"],b/"candidate","audit" if new["shared"] else "post")):
            accepted,reason=chain.release(stage,reviews.get(review))
            decisions[mode]=dict(accepted=accepted,reason=reason,review=review)
            if accepted:
                dest=out/key/mode
                dest.mkdir(parents=True)
                for ext in ("sch","brd"):
                    name="board."+ext
                    shutil.copyfile(source/name,dest/name)
                check(read(dest)==read(source),"changed copy")
        save(out/(key+".json"),dict(reviews=reviews,decisions=decisions))
    save(root/"sealed.json",final_snapshot(root))


def final_snapshot(root):
    return snapshots(root,["decisions","probe-receipts","audit-receipts","post-receipts","physics"])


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
        from measure import grade
        grade(args.root)
