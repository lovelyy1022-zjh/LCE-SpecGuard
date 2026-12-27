"""Supplemental strict positions, run separately after primary rules freeze.

Run in order freeze, mask, prepare, review, finish, grade. Only mask and review
with an explicit positive --cap send requests. Use a fresh output directory.
"""
import argparse
from copy import deepcopy
from pathlib import Path
import json
import random

from single_inputs import b,sha,digest,save,obj,check,read,HERE,prepare,provenance,core
from single_flow import prepared,state
from fresh_single import classes
from limit_calls import one,send,sol
import single_run

SEED=28091305


def algorithms():
    return {p:digest(HERE/p) for p in ["publish_extra.py","publish_extra_sources.py",
        "extra_sources.json","single_run.py","selective.py","landing_single.py","one_proof.py",
        "masked_residual.py","single_score.py","policy.md"]}


def variants(doc,rng):
    refs=sorted(b._targets(doc))
    labels=classes(doc)
    pool=[r for r in refs if labels[r]["templateFree"]]
    check(pool and len(refs)>=3,"strict position required")
    yield deepcopy(doc),[],"clean"
    for r in pool:
        other,contact=rng.sample([n for n in refs if n!=r],2)
        for mode in (None,"value","common"):
            t=deepcopy(doc)
            faults=[b._inject(t,r,"lost",rng)]
            if mode:
                faults.append(b._inject(t,other,mode,rng,high=bool(rng.getrandbits(1))))
                faults.append(b._inject(t,contact,"open",rng))
            yield t,faults,"lost-"+mode+"-open" if mode else "lost"


def freeze(sources,root):
    from publish_extra_sources import read_pairs
    boards=read_pairs(sources)
    check(boards,"no additional projects")
    root.mkdir(parents=True)
    (root/"first-requests").mkdir()
    originals={}
    cases={}
    jobs={}
    for board,pair in sorted(boards.items()):
        origin=sha(b._pack([sha(pair[n]) for n in b._EXT]))
        check(origin not in originals,"duplicate board")
        originals[origin]=b._write_pair(root/"truth"/"originals"/origin,pair)
        for doc,sites,kind in variants(b._parse(pair),random.Random(f"{SEED}-{origin}")):
            data=b._serialize(doc)
            key=sha(b._pack([sha(data[n]) for n in b._EXT]))[:24]
            check(key not in cases,"duplicate case")
            path=root/"inbox"/key
            b._write_pair(path,data)
            cases[key]=dict(id=key,board="extra-"+board,kind=kind,truth=sites,origin=origin,group="main")
            jobs[key]=prepare(path)[1]
    save(root/"truth"/"answers.json",dict(cases=cases,originals=originals))
    save(root/"freeze.json",dict(code=algorithms(),prior=provenance(),core=core(),jobs=jobs,
             answers=sha((root/"truth"/"answers.json").read_bytes())))
    print("sealed",len(boards),len(cases),sha((root/"freeze.json").read_bytes()))


def requests(root,phase,jobs):
    lookup={}
    if phase=="review":
        check(obj(root/"prepared.json")==prepared(root),"changed preparation")
    for k in sorted(jobs):
        folder=root/("first-requests" if phase=="mask" else "loops")/k
        requests=(jobs[k] if phase=="mask" else obj(folder/"single.json"))["requests"]
        for name,h in requests.items():
            raw=(folder/name).read_bytes()
            key=sha(name.encode()+b"/"+raw)[:24]
            saved=lookup.setdefault(key,dict(name=name,raw=raw,owners=[]))
            check(sha(raw)==h and saved["name"]==name and saved["raw"]==raw,"request drift")
            saved["owners"].append(k)
    return lookup


def responses(root,phase,jobs):
    entries=requests(root,phase,jobs)
    folder=root/(phase+"-receipts")
    for suffix in ("started","json"):
        check({p.stem for p in folder.glob("*."+suffix)}==set(entries),"receipt drift")
    results={k:{} for k in jobs}
    for token,item in entries.items():
        v=one(folder/(token+".json"),item["raw"],False)
        for k in item["owners"]:
            results[k][item["name"]]=dict(owner=item["owners"][0],answer=v["answer"],usage=v["usage"])
    return results


def seal(root):
    return dict(freeze=sha((root/"freeze.json").read_bytes()),prepared=prepared(root),release=state(root))


def grade(root,jobs,output):
    from single_score import report_case
    from publish_sites import part
    check(seal(root)==obj(root/"locked.json"),"invalid seal")
    first=responses(root,"mask",jobs)
    second=responses(root,"review",jobs)
    path=root/"truth"/"answers.json"
    check(sha(path.read_bytes())==obj(root/"freeze.json")["answers"],"changed answers")
    manifest=obj(path)
    rows=[]
    for k,trial in sorted(manifest["cases"].items()):
        origin=trial["origin"]
        gold=b._seal_read(root/"truth"/"originals"/origin,manifest["originals"][origin])
        doc=b._parse(gold)
        receipts={**first[k],**second[k]}
        usage={n:u["usage"] for n,u in receipts.items() if u["owner"]==k}
        shared={n:u["owner"] for n,u in receipts.items() if u["owner"]!=k}
        record=report_case(root,dict(trial,usage=usage,shared=shared),gold,b._view(doc)[0],doc,classes(doc))
        public={name:record[name] for name in ("board","kind","id","truth","templateFree","usage","shared",
                                                  "bill","edits","barriers","local","localOK")}
        check(record["templateFree"]==bool(trial["truth"]),"strict label")
        for arm in "ABC":
            public[arm]=dict(record[arm])
            public[arm].pop("reason",None)
            if trial["truth"] and record[arm]["preview"]:
                lost=trial["truth"][0][5:]
                candidate=read(root/"loops"/k/("selected" if arm=="C" else "examined"))
                public[arm]["site"]=part(doc,b._parse(candidate),lost)
        rows.append(public)
    fees=sol.cost([v for row in rows for v in row["usage"].values()])
    byarm={}
    from pair_score import measure
    for kind in ("all","clean","lost","lost-value-open","lost-common-open"):
        batch=[row for row in rows if kind=="all" or row["kind"]==kind]
        byarm[kind]={arm:measure(batch,arm) for arm in "ABC"}
    report=dict(stage="additional strict sites only",seed=SEED,code=algorithms(),fees=fees,rows=rows,
                seal=sha((root/"locked.json").read_bytes()),summary=byarm)
    check(seal(root)==obj(root/"locked.json"),"changed after score")
    with output.open("x",encoding="utf8",newline="\n") as f:
        json.dump(report,f,sort_keys=True,indent=1,allow_nan=False)
        f.write("\n")
    print(fees,byarm["all"]["C"])


def main(args):
    root,phase=args.root,args.phase
    if phase not in ("mask","review"):
        check(not args.cap,"offline stage")
    if phase=="freeze":
        return freeze(args.sources,root)
    lock=obj(root/"freeze.json")
    check(lock["code"]==algorithms() and lock["prior"]==provenance() and lock["core"]==core(),
          "frozen code mismatch")
    jobs=lock["jobs"]
    if phase in ("mask","review"):
        raw={k:v["raw"] for k,v in requests(root,phase,jobs).items()}
        pending=sum(not (root/(phase+"-receipts")/(k+".json")).exists() for k in raw)
        check(0<=args.cap<=288 and (not args.cap or args.cap>=pending),"request cap")
        send(root,raw,phase,pending if args.cap else 0)
    elif phase=="prepare":
        (root/"loops").mkdir(exist_ok=True)
        for k,answers in responses(root,"mask",jobs).items():
            single_run.run_one(root,k,answers)
        save(root/"prepared.json",prepared(root))
    elif phase=="finish":
        single_run.finish(root,responses(root,"review",jobs))
        check(prepared(root)==obj(root/"prepared.json"),"preview changed")
        save(root/"locked.json",seal(root))
    elif phase=="grade":
        grade(root,jobs,args.output)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("phase",choices="freeze mask prepare review finish grade".split())
    p.add_argument("root",type=Path)
    p.add_argument("--cap",type=int,default=0)
    p.add_argument("--sources",type=Path)
    p.add_argument("--output",type=Path)
    main(p.parse_args())
