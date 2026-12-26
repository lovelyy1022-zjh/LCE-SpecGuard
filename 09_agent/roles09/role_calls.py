"""Metered, bounded inference on blinded data only. No prediction labels."""
import json
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
import argparse
import re
from role_inputs import core,sha,read
from field_request import sol,one


def obj(p):
    return json.loads(p.read_bytes(),object_pairs_hook=sol.api._unique)


def check(ok,msg):
    if not ok:
        raise ValueError(msg)


def jobs(root):
    data=obj(root/"freeze.json")
    check(data["code"]==core(),"code drift")
    result={}
    for key,job in data["jobs"].items():
        check(re.fullmatch("[0-9a-f]{24}",key),"case key")
        files=read(root/"inbox"/key)
        check(job["files"]=={k:sha(v) for k,v in files.items()},"input drift")
        raw=(root/"first-requests"/key).read_bytes()
        check(sha(raw)==job["request"],"payload drift")
        result[key]=raw
    return result


def send(root,requests,stage,count):
    folder=root/(stage+"-receipts")
    todo=[]
    for key,raw in requests.items():
        check(re.fullmatch("[a-f0-9]{24}",key) and len(raw)<50000,"unexpected request")
        p=folder/(key+".json")
        if p.exists():
            one(p,raw,False)
        elif p.with_suffix(".started").exists():
            raise RuntimeError("unresolved earlier request")
        else:
            todo.append((p,raw))
    check(0<=count<=len(todo)<=len(requests)<=288,"request cap")
    print(stage,"planned",len(requests),"pending",len(todo),"new",count,flush=True)
    done=[]
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures=[pool.submit(one,p,raw,True) for p,raw in todo[:count]]
        for f in as_completed(futures):
            done.append(f.result()["usage"])
            if len(done)%32==0 or len(done)==count:
                print(stage,sol.cost(done),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("root",type=Path)
    p.add_argument("--send",type=int,default=0)
    args=p.parse_args()
    send(args.root,jobs(args.root),"first",args.send)
