"""Independent new projects with native one-sided evidence. No masked or paid calls."""
from concurrent.futures import ProcessPoolExecutor
from copy import deepcopy
from pathlib import Path
import argparse
import random
import json

from release_inputs import b,sha,read,save,obj,digest,check,HERE,provenance,core
from release_flow import stamp
from order_trials import infer
from role_score import restored
from joint_scan import gate
from analysis_cache import read_only_job
import view_order
from run_pair import snapshots

SEED=28091531


def versions(root):
    files=["publish_positive.py","publish_positive_sources.py","positive_sources.json"]
    return dict(core=core(),main=stamp(root.parents[1]/"run1"),upstream=provenance(),
                extra={f:digest(HERE/f) for f in files})


def freeze(root):
    from publish_positive_sources import read_pairs
    pairs=read_pairs(root.parent/"sources")
    check(pairs,"no projects")
    lock=versions(root)
    root.mkdir()
    jobs={}
    cases={}
    originals={}
    def add(board,data,ref,mode):
        h={ext:sha(data[ext]) for ext in b._EXT}
        k=sha(b._pack([h[ext] for ext in b._EXT]))[:24]
        check(k not in jobs,"duplicate positive trial")
        b._write_pair(root/"inbox"/k,data)
        jobs[k]=h
        cases[k]=dict(board=board,ref=ref,mode=mode)
    for board,pair in sorted(pairs.items()):
        doc=b._parse(pair)
        eligible=set(view_order.inspect(pair)) & set(b._targets(doc))
        check(eligible,"no natural support")
        originals[board]=b._write_pair(root/"truth"/"originals"/board,pair)
        add(board,pair,None,"clean")
        for r in sorted(eligible):
            for name in ("high","low"):
                changed=deepcopy(doc)
                b._inject(changed,r,"common",random.Random(f"{SEED}/{board}/{r}/{name}"),high=name=="high")
                add(board,b._serialize(changed),r,name)
    save(root/"truth"/"key.json",dict(originals=originals,cases=cases))
    save(root/"freeze.json",dict(versions=lock,jobs=jobs,answers=sha((root/"truth"/"key.json").read_bytes())))
    print("sealed projects and cases",len(pairs),len(jobs))


def predict(job):
    root,k,files=job
    state=read(root/"inbox"/k)
    check(all(sha(state[e])==h for e,h in files.items()),"changed input")
    dest=root/"decisions"/(k+".json")
    if dest.exists():
        return
    with read_only_job():
        cards,previews,eligible=infer(state)
        hits=sorted(previews)
        if hits:
            trial=view_order.preview(state,hits)
            check(gate.snapshot(root/"decisions"/k,trial)==trial,"changed output")
        decision=dict(hits=hits,evidence={r:c["manufacturerPresent"] for r,c in cards.items()},
                      eligible=sorted(eligible))
    save(dest,decision)


def seal(root):
    return dict(frozen=sha((root/"freeze.json").read_bytes()),decisions=snapshots(root,["decisions"]))


def solve(root,jobs):
    (root/"decisions").mkdir(exist_ok=True)
    with ProcessPoolExecutor(max_workers=2) as pool:
        for n,_ in enumerate(pool.map(predict,[(root,k,h) for k,h in sorted(jobs.items())]),1):
            if n%20==0:
                print("offline",n,flush=True)
    save(root/"locked.json",seal(root))
    print("locked",len(jobs))


def score(root,output):
    check(obj(root/"locked.json")==seal(root),"decision drift")
    path=root/"truth"/"key.json"
    check(sha(path.read_bytes())==obj(root/"freeze.json")["answers"],"key drift")
    labels=obj(path)
    rows=[]
    for board,files in labels["originals"].items():
        pair=b._seal_read(root/"truth"/"originals"/board,files)
        gold=b._parse(pair)
        for k,info in labels["cases"].items():
            if info["board"]!=board:
                continue
            rec=obj(root/"decisions"/(k+".json"))
            r=info["ref"]
            hits=rec["hits"]
            target=[r] if r else []
            ok=bool(r in hits and restored(read(root/"decisions"/k),gold,r))
            rows.append(dict(info,id=k,found=r in hits,matched=ok,eligible=r in rec["eligible"],
                             manufacturer=rec["evidence"].get(r),other=len(set(hits)-set(target))))
    summary={}
    for mode in ("clean","high","low","wrong"):
        batch=[r for r in rows if r["mode"]==mode or mode=="wrong" and r["ref"]]
        summary[mode]=dict(cases=len(batch),projects=len({r["board"] for r in batch}),
            positions=len({(r["board"],r["ref"]) for r in batch if r["ref"]}),
            manufacturer=sum(bool(r["manufacturer"]) for r in batch),
            **{k:sum(r[k] for r in batch) for k in ("found","matched","eligible","other")})
    record=dict(summary=summary,rows=rows,seed=SEED,code=versions(root)["extra"],
                decoder=digest(HERE.parent/"oneside09"/"view_order.py"),
                seal=sha((root/"locked.json").read_bytes()))
    with output.open("x",encoding="utf8",newline="\n") as f:
        json.dump(record,f,sort_keys=True,indent=1)
        f.write("\n")
    print(summary)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("phase",choices=("freeze","solve","grade"))
    cli.add_argument("root",type=Path)
    cli.add_argument("--output",type=Path)
    args=cli.parse_args()
    if args.phase=="freeze":
        freeze(args.root)
    else:
        plan=obj(args.root/"freeze.json")
        check(plan["versions"]==versions(args.root),"algorithm drift")
        if args.phase=="solve":
            solve(args.root,plan["jobs"])
        else:
            score(args.root,args.output)
