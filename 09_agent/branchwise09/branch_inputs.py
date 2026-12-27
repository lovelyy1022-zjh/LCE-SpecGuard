"""Immutable input provenance for the new cohort. Use the original limits09 case builder."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from copy import deepcopy
import random
import sys

HERE=Path(__file__).resolve().parent
BASE=HERE.parent/"limits09"
PRIOR=HERE.parent/"loop09"
PAIR=HERE.parent/"intentpair09"
sys.path[:0]=[str(PAIR),str(PRIOR),str(BASE)]
from limit_inputs import analyze,b,read,sha,save,paired_variants,prepare,core
from limit_calls import obj,check

SEED=27091289


def digest(path):
    return sha(path.read_bytes().replace(b"\r\n",b"\n"))


def provenance():
    names=["branch_inputs.py","fresh_branch.py","sources.json","protocol.md","branch_flow.py","call_pool.py"]
    names.extend("../limits09/"+p.name for p in BASE.glob("*.py") if not p.name.startswith("test_"))
    names.extend("../loop09/"+p.name for p in PRIOR.glob("*.py") if not p.name.startswith("test_"))
    names.extend("../intentpair09/"+p.name for p in PAIR.glob("*.py") if not p.name.startswith("test_"))
    return {p:digest(HERE/p) for p in sorted(names)}


def check_inputs(root):
    archive=obj(root/"freeze.json")
    check(archive["seed"]==SEED and archive["pair"]==provenance(),"changed cohort or prior rules")
    check(archive["code"]==core() and len(archive["jobs"])==288,"base changed")
    return archive


def variants(doc,refs,rng):
    from fresh_branch import classes
    labels=classes(doc)
    pool=rng.sample(sorted(refs),len(refs))
    pool.sort(key=lambda r:(not (labels[r]["strictPeer"] and labels[r]["noClass"]),not labels[r]["through"])+tuple(not labels[r][s] for s in
              ("strictPeer","noPeer","noPackage","noClass","unique")))
    pool=pool[:4]
    # Do not correlate a particular difficulty with one value fault type.
    rng.shuffle(pool)
    n=0
    for row in paired_variants(doc,refs,rng):
        if row[0]=="main" and row[1]=="lost":
            t=deepcopy(doc)
            yield "main","lost",t,[b._inject(t,pool[n],"lost",rng)],None
            n+=1
        else:
            yield row
    for j,a in enumerate(pool):
        value,contact=rng.sample(sorted(set(refs)-{a}),2)
        t=deepcopy(doc)
        mode="common" if j%2 else "value"
        edits=[b._inject(t,a,"lost",rng),
               b._inject(t,value,mode,rng,high=bool(rng.getrandbits(1))),
               b._inject(t,contact,"open",rng)]
        yield "main","lost-"+mode+"-open",t,edits,None


def inject(args):
    root,board,pair=args
    doc=b._parse(pair)
    origin=sha(b._pack([sha(pair[k]) for k in b._EXT]))
    original=b._write_pair(root/"truth"/"originals"/origin,pair)
    cases={}
    for group,kind,trial,sites,fixed in variants(doc,b._targets(doc),random.Random(f"{SEED}:{origin}")):
        data=b._serialize(trial)
        key=sha(b._pack([sha(data[k]) for k in b._EXT]))[:24]
        check(key not in cases,"duplicate mutation")
        cases[key]=dict(board=board,origin=origin,kind=kind,group=group,sites=sites,
                        repaired=fixed,files=b._write_pair(root/"inbox"/key,data))
    return origin,original,cases


def freeze(sources,root):
    from fresh_branch import read_pairs
    inputs=read_pairs(sources)
    check(len(inputs)==12,"expected twelve independent projects")
    root.mkdir(parents=True)
    record=dict(seed=SEED,originals={},cases={})
    before,prior=provenance(),core()
    with ProcessPoolExecutor(max_workers=6) as pool:
        for k,files,batch in pool.map(inject,[(root,n,f) for n,f in sorted(inputs.items())]):
            check(k not in record["originals"] and len(batch)==24 and
                  not set(batch)&set(record["cases"]),"non-independent inputs")
            record["originals"][k]=files
            record["cases"].update(batch)
        raw=b._pack(record)
        (root/"truth"/"manifest.json").write_bytes(raw)
        (root/"first-requests").mkdir()
        jobs=dict(pool.map(prepare,sorted((root/"inbox").iterdir())))
    check(len(jobs)==288 and before==provenance() and prior==core(),"freeze changed")
    save(root/"freeze.json",dict(seed=SEED,code=prior,pair=before,seal=sha(raw),jobs=jobs))
    check_inputs(root)
    print("sealed",len(inputs),len(jobs),sha((root/"freeze.json").read_bytes()))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("sources",type=Path)
    cli.add_argument("root",type=Path)
    args=cli.parse_args()
    freeze(args.sources,args.root)
