"""Post-discovery intervention on the extra board, never merged into the blind score.

Change only the presence of an explicitly simulated maker name. Preserve all original
order codes, component values, positions and wiring. Reuse identical model inputs.
"""
import argparse
from pathlib import Path
from copy import deepcopy
from concurrent.futures import ProcessPoolExecutor
from xml.etree import ElementTree as ET
import json
from release_inputs import b,sha,digest,save,obj,check,read,HERE,prepare,provenance,core
from release_flow import prepared,state,stamp
from fresh_single import classes
from limit_calls import one,send,sol
import release_run
import view_order

SEED=28091531


def algorithms():
    records={p:digest(HERE/p) for p in ["publish_intervention.py","publish_positive.py",
        "publish_positive_sources.py","positive_sources.json","release_run.py","joint_release.py",
        "order_release.py","release_score.py","gap_release.py","policy.md"]}
    return records


def with_manufacturer(pair,selected):
    doc=b._parse(pair)
    for r,t in selected.items():
        check(t["series"]=="Yageo RC" and not t["manufacturerPresent"],"intervention requires missing manufacturer")
        node=doc["sch"].find(".//parts/part[@name='"+r+"']") if t["side"]=="sch" else (
             doc["brd"].find(".//elements/element[@name='"+r+"']"))
        check(node is not None,"missing instance")
        ET.SubElement(node,"attribute",name="Manufacturer",value="Yageo")
    return b._serialize(doc)


def freeze(sources,root):
    from publish_positive_sources import read_pairs
    from publish_positive import seal as frozen
    prior=root.parent/"blind"
    check(obj(prior/"locked.json")==frozen(prior),"previous decision seal")
    stamp(root.parents[1]/"run1")
    board=read_pairs(sources)["z01"]
    selected={r:v for r,v in view_order.inspect(board).items() if r in b._targets(b._parse(board))}
    check(len(selected)==5,"site count changed")
    previous=obj(prior/"truth"/"key.json")
    root.mkdir()
    (root/"first-requests").mkdir()
    originals={}
    cases={}
    jobs={}
    for arm in ("natural","simulated"):
        def convert(data):
            return with_manufacturer(data,selected) if arm=="simulated" else data
        originals[arm]=b._write_pair(root/"truth"/"originals"/arm,convert(board))
        for k,e in previous["cases"].items():
            check(e["board"]=="z01","extra sources differ")
            raw=read(prior/"inbox"/k)
            check(sha(b._pack([sha(raw[n]) for n in b._EXT]))[:24]==k,"source drift")
            data=convert(raw)
            key=sha(b._pack([sha(data[n]) for n in b._EXT]))[:24]
            check(key not in jobs,"duplicate")
            path=root/"inbox"/key
            b._write_pair(path,data)
            truth=["common:"+e["ref"]] if e["ref"] else []
            cases[key]=dict(id=key,board=arm,kind="common" if truth else "clean",truth=truth,
                            origin=arm,group="main",matchedInput=k)
            jobs[key]=prepare(path)[1]
    save(root/"truth"/"answers.json",dict(cases=cases,originals=originals))
    save(root/"freeze.json",dict(code=algorithms(),prior=provenance(),core=core(),jobs=jobs,
             answers=sha((root/"truth"/"answers.json").read_bytes())))
    print("sealed",len(cases),sha((root/"freeze.json").read_bytes()))


def requests(root,phase,jobs):
    lookup={}
    if phase=="review":
        check(obj(root/"prepared.json")==prepared(root),"changed preparation")
    for k in sorted(jobs):
        folder=root/("first-requests" if phase=="mask" else "loops")/k
        requests=(jobs[k] if phase=="mask" else obj(folder/"release.json"))["requests"]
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
    from release_score import report_case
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
        public={name:record[name] for name in ("board","kind","id","truth","usage","shared","bill",
                   "edits","local","localOK","rebuilt","disputes","qualified","unqualified","A","B","C")}
        public["pair"]=trial["matchedInput"]
        rows.append(public)
    fees=sol.cost([v for row in rows for v in row["usage"].values()])
    byarm={}
    from pair_score import measure
    for kind in ("natural","simulated"):
        batch=[row for row in rows if row["board"]==kind]
        byarm[kind]={arm:measure(batch,arm) for arm in "ABC"}
    report=dict(stage="supplemental intervention only",seed=SEED,code=algorithms(),fees=fees,rows=rows,
                seal=sha((root/"locked.json").read_bytes()),summary=byarm)
    check(seal(root)==obj(root/"locked.json"),"changed after score")
    with output.open("x",encoding="utf8",newline="\n") as f:
        json.dump(report,f,sort_keys=True,indent=1,allow_nan=False)
        f.write("\n")
    print(fees)
    for k,arms in byarm.items():
        print(k,arms["C"])


def run_one_job(args):
    release_run.run_one(*args)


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
        calls=responses(root,"mask",jobs)
        with ProcessPoolExecutor(max_workers=2) as workers:
            list(workers.map(run_one_job,[(root,k,a) for k,a in calls.items()]))
        save(root/"prepared.json",prepared(root))
    elif phase=="finish":
        release_run.finish(root,responses(root,"review",jobs))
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
