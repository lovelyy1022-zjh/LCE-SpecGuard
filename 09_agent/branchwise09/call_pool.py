"""Charge only the owner of an exactly identical, same-stage model request.

Aliases carry the complete source receipt for legacy readers, its request hash
and an explicit .shared pointer. A shared entry is never a second paid call.
"""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path
import time
import re
from branch_inputs import sha,obj,check
from limit_calls import one,sol
from limit_driver import verify


def check_shared(root,name,key,raw):
    dest=root/(name+"-receipts")/(key+".json")
    flag=dest.with_suffix(".shared")
    if not flag.exists():
        return None
    owner=flag.read_text("ascii")
    check(re.fullmatch("[0-9a-f]{24}",owner),"invalid share")
    path=dest.with_name(owner+".json")
    check(not path.with_suffix(".shared").exists() and path.read_bytes()==dest.read_bytes(),
          "invalid alias")
    check(path.with_suffix(".started").read_bytes()==dest.with_suffix(".started").read_bytes(),
          "request digest mismatch")
    one(path,raw,False)
    return owner


def alias(root,name,key,owner,raw):
    folder=root/(name+"-receipts")
    src=folder/(owner+".json")
    dst=folder/(key+".json")
    one(src,raw,False)
    check(owner!=key and not src.with_suffix(".shared").exists(),"alias chain")
    check(not dst.exists() and not dst.with_suffix(".started").exists(),"alias collision")
    with dst.with_suffix(".shared").open("x",encoding="ascii") as f:
        f.write(owner)
    # Preserve the upstream request signature for the read-only legacy validator.
    for suffix in (".started",".json"):
        with dst.with_suffix(suffix).open("xb") as f:
            f.write(src.with_suffix(suffix).read_bytes())
    check_shared(root,name,key,raw)


def dispatch(root,second,cap):
    keys=verify(root)
    check(0<cap<=len(keys)*(2 if second else 7),"budget cap")
    parent="revised" if second else "working"
    names=("audit","post") if second else ("probe","options","masked","board00","board01","board02","board03")
    registered={}
    pending={}
    billed=[]
    todo=set(keys)
    logical=0
    end=time.monotonic()+2700
    for name in names:
        folder=root/(name+"-receipts")
        for marker in folder.glob("*.started"):
            check(marker.with_suffix(".json").exists(),"unresolved send")
        for path in folder.glob("*.json"):
            if not path.with_suffix(".shared").exists():
                digest=path.with_suffix(".started").read_text("ascii")
                check((name,digest) not in registered,"multiple owners")
                registered[name,digest]=path.stem
    with ThreadPoolExecutor(max_workers=6) as pool:
        while todo or pending:
            for key in sorted(todo):
                if len(pending)>=18:
                    break
                folder=root/parent/key
                stage=folder/"staged.json"
                if not stage.is_file() or time.time()-stage.stat().st_mtime<2:
                    continue
                for name,record in sorted(obj(stage)["requests"].items()):
                    check(name in names,"unknown model pass")
                    raw=(folder/name).read_bytes()
                    digest=sha(raw)
                    check(digest==record["digest"] and 0<len(raw)<50000,"projection drift")
                    logical+=1
                    check(logical<=cap,"budget cap")
                    path=root/(name+"-receipts")/(key+".json")
                    owner=registered.setdefault((name,digest),key)
                    if path.exists():
                        ptr=check_shared(root,name,key,raw)
                        check((ptr or key)==owner,"wrong receipt owner")
                        if not ptr:
                            billed.append(one(path,raw,False)["usage"])
                    elif owner==key:
                        f=pool.submit(one,path,raw,True)
                        pending[f]=(name,key,raw,[])
                    else:
                        item=next((v for v in pending.values() if v[0:2]==(name,owner)),None)
                        if item:
                            check(item[2]==raw,"input mismatch")
                            item[3].append(key)
                        else:
                            alias(root,name,key,owner,raw)
                todo.remove(key)
            if pending:
                for f in wait(pending,timeout=.5,return_when=FIRST_COMPLETED)[0]:
                    name,key,raw,followers=pending.pop(f)
                    try:
                        billed.append(f.result()["usage"])
                    except Exception as err:
                        print("interrupted",name,key,type(err).__name__,flush=True)
                        raise
                    for other in followers:
                        alias(root,name,other,key,raw)
                    if len(billed)%40==0:
                        print(parent,logical,sol.cost(billed),flush=True)
            else:
                time.sleep(.5)
            check(time.monotonic()<end,"stage timeout")
    print(parent,logical,"shared",logical-len(billed),sol.cost(billed),flush=True)
