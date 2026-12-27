"""Only mask and review can send projections. Evidence and decisions are sealed separately."""
import argparse
from pathlib import Path
from release_inputs import check_inputs,check,obj,save,sha,digest,HERE,read
from limit_calls import one,send,sol
from run_pair import snapshots


def stamp(root,create=False):
    names=sorted([p.name for p in HERE.glob("*.py") if not p.name.startswith(("test_","view_","recount","publish_"))]+["policy.md"])
    locked=dict(files={f:digest(HERE/f) for f in names},
                freeze=sha((root/"freeze.json").read_bytes()))
    path=root/"rules.json"
    if create and not path.exists():
        save(path,locked)
    check(obj(path)==locked,"changed repair rule")
    return locked


def catalog(root,phase):
    jobs=check_inputs(root)["jobs"]
    if phase=="review":
        check(obj(root/"prepared.json")==prepared(root),"proposals changed")
    entries={}
    for k in sorted(jobs):
        if phase=="mask":
            folder=root/"first-requests"/k
            requests=jobs[k]["requests"]
        else:
            folder=root/"loops"/k
            requests=obj(folder/"release.json")["requests"]
        for name,h in sorted(requests.items()):
            raw=(folder/name).read_bytes()
            check(0<len(raw)<50000 and sha(raw)==h,"changed projection")
            token=sha((name.encode() if phase=="mask" else b"review")+b"/"+raw)[:24]
            record=entries.setdefault(token,dict(name=name,raw=raw,keys=[]))
            check((phase=="review" or record["name"]==name) and record["raw"]==raw,"ambiguous key")
            record["keys"].append((k,name))
    return entries


def dispatch(root,phase,cap):
    entries=catalog(root,phase)
    folder=root/(phase+"-receipts")
    requests={k:e["raw"] for k,e in sorted(entries.items())}
    absent=[t for t in requests if not (folder/(t+".json")).is_file()]
    print(phase,"logical",sum(len(e["keys"]) for e in entries.values()),"unique",len(entries),
          "pending",len(absent),flush=True)
    check(0<=cap<=864 and (not cap or len(absent)<=cap),"insufficient cap")
    for t in folder.glob("*.started"):
        check(t.stem in requests and t.with_suffix(".json").is_file(),"verify incomplete send")
    for i in range(0,len(entries),288):
        batch=dict(list(requests.items())[i:i+288])
        send(root,batch,phase,sum(k in absent for k in batch) if cap else 0)


def observations(root,phase):
    records=catalog(root,phase)
    folder=root/(phase+"-receipts")
    for ext in ("started","json"):
        check({p.stem for p in folder.glob("*."+ext)}==set(records),"receipt inventory")
    grouped={k:{} for k in check_inputs(root)["jobs"]}
    costs=[]
    for key,entry in records.items():
        item=one(folder/(key+".json"),entry["raw"],False)
        costs.append(item["usage"])
        for k,name in entry["keys"]:
            grouped[k][name]=dict(owner=entry["keys"][0][0],
                       answer=item["answer"],usage=item["usage"])
    print(phase,sol.cost(costs),flush=True)
    return grouped


def prepared(root):
    return snapshots(root,["first-requests","mask-receipts","loops","loop-physics"])


def state(root):
    return snapshots(root,["review-receipts","loop-verdicts"])


def confirm(root):
    check(obj(root/"prepared.json")==prepared(root),"proposal drift")
    check(obj(root/"locked.json")==dict(code=stamp(root),cases=state(root),
            base=sha((root/"prepared.json").read_bytes())),"decision seal drift")


def main(root,phase,cap):
    check_inputs(root)
    if phase in ("mask","review"):
        if phase=="review":
            stamp(root)
        dispatch(root,phase,cap)
    elif cap:
        raise ValueError("offline stage")
    elif phase=="lock":
        print(stamp(root,True))
    else:
        stamp(root)
        if phase=="grade":
            confirm(root)
            from release_score import grade
            grade(root)
            confirm(root)
            return
        import release_run
        if phase=="prepare":
            release_run.prepare(root,observations(root,"mask"))
            save(root/"prepared.json",prepared(root))
        if phase=="finish":
            release_run.finish(root,observations(root,"review"))
            check(obj(root/"prepared.json")==prepared(root),"changed proposals")
            save(root/"locked.json",dict(code=stamp(root),cases=state(root),
                 base=sha((root/"prepared.json").read_bytes())))
            confirm(root)
            print("sealed",sha((root/"locked.json").read_bytes()))
    check_inputs(root)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument("phase",choices="mask lock prepare review finish grade".split())
    p.add_argument("root",type=Path)
    p.add_argument("--cap",type=int,default=0)
    args=p.parse_args()
    main(args.root,args.phase,args.cap)
