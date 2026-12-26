"""Independent source freeze and extended per-project cases. Does not call a model."""
from pathlib import Path
import random
import argparse
import sys
from copy import deepcopy

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent),str(HERE.parent/"field09"),str(HERE.parent/"reblind09"),str(HERE.parent/"inverse09"),str(HERE.parent/"operating09")]
from field09 import blind as b
from field_run import save,sha,read,analyze,payload

from prepare_new import variants as paired_variants
from concurrent.futures import ProcessPoolExecutor


SEED = 47305811


def core():
    names = ["fresh_roles.py","sources.json","role_inputs.py","role_calls.py","protocol.md",
             "../graph09/reason72.py","../../src/lce_specguard/field_constraints.py",
             "../../src/lce_specguard/branch_checks.py"]
    for sub in ("operating09","inverse09","reblind09","field09","witness09","net09","equiv09","function09","recover09","power09","intent09","spice09"):
        names.extend("../"+sub+"/"+p.name for p in sorted((HERE.parent/sub).glob("*.py"))
                     if not p.name.startswith("test_"))
    return {n:sha((HERE/n).read_bytes().replace(b"\r\n",b"\n")) for n in names}


def classes(doc):
    """Only used by the sampler and post-seal scorer. Never sent to a predictor."""
    from geo_rebuild import anchors, signature, nominal
    ps,es,_,_,_,pins=anchors.connectivity(anchors.electrical_data(doc))
    def identities(r):
        k=r[0]
        nets=tuple(sorted(pins[r].values()))
        ds=ps[r].get("deviceset")
        pkg=es[r].get("package")
        return ((k,nets),(k,ds,tuple(signature(nets))),(k,pkg),
                (k,tuple(signature(nets))))
    ids={r:identities(r) for r in ps.keys() & es.keys() if r.startswith(("R","C")) and r in pins}
    from collections import Counter
    counts=[Counter(v[i] for v in ids.values()) for i in range(4)]
    def label(r):
        net,model,pkg,role=[counts[i][v]==1 for i,v in enumerate(ids[r])]
        generic=not nominal(r[0],ps[r].get("deviceset",""))
        return dict(unique=net,isolated=model,noPeer=net and model and generic,
                    noPackage=pkg,strictPeer=net and model and generic and pkg,
                    noClass=generic and net and role)
    return {r:label(r) for r in ids}


def variants(doc,refs,rng):
    labels=classes(doc)
    pool=rng.sample(sorted(refs),len(refs))
    pool.sort(key=lambda r:tuple(not labels[r][s] for s in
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
    workspace,board,pair=args
    doc=b._parse(pair)
    origin=sha(b._pack([sha(pair[k]) for k in b._EXT]))
    original=b._write_pair(workspace/"truth"/"originals"/origin,pair)
    cases={}
    for group,kind,trial,sites,fixed in variants(doc,b._targets(doc),random.Random(f"{SEED}:{origin}")):
        data=b._serialize(trial)
        key=sha(b._pack([sha(data[k]) for k in b._EXT]))[:24]
        cases[key]=dict(board=board,origin=origin,kind=kind,group=group,
            sites=sites,repaired=fixed,files=b._write_pair(workspace/"inbox"/key,data))
    return origin,original,cases


def seal_inputs(originals,root,pool):
    root.mkdir(parents=True,exist_ok=False)
    manifest=dict(seed=SEED,originals={},cases={})
    for origin,pair,cases in pool.map(inject,[(root,k,v) for k,v in sorted(originals.items())]):
        if origin in manifest["originals"] or set(cases)&set(manifest["cases"]) or len(cases)!=24:
            raise ValueError("duplicate source or case")
        manifest["originals"][origin]=pair
        manifest["cases"].update(cases)
    raw=b._pack(manifest)
    (root/"truth"/"manifest.json").write_bytes(raw)
    return sha(raw)


def prepare(path):
    data=read(path)
    raw=payload(analyze(data)[0])
    with (path.parents[1]/"first-requests"/path.name).open("xb") as f:
        f.write(raw)
    return path.name,dict(request=sha(raw),files={k:sha(v) for k,v in data.items()})


def freeze(sources,root):
    from fresh_roles import read_pairs
    originals = read_pairs(sources)
    if len(originals)!=12:
        raise ValueError("requires 12 new paired boards")
    stamp=core()
    jobs={}
    requests=root/"first-requests"
    with ProcessPoolExecutor(max_workers=6) as pool:
        seal=seal_inputs(originals,root,pool)
        requests.mkdir()
        print("injected",len(originals),flush=True)
        for key,row in pool.map(prepare,sorted((root/"inbox").iterdir())):
            jobs[key]=row
            if len(jobs)%40==0:
                print("prepared",len(jobs),flush=True)
    if stamp!=core() or len(jobs)!=len(originals)*24:
        raise ValueError("freeze drift")
    save(root/"freeze.json",dict(seed=SEED,code=stamp,seal=seal,jobs=jobs))
    print("frozen",len(originals),len(jobs),len({j["request"] for j in jobs.values()}),
          sha((root/"freeze.json").read_bytes()))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("sources",type=Path)
    p.add_argument("root",type=Path)
    args=p.parse_args()
    freeze(args.sources,args.root)
