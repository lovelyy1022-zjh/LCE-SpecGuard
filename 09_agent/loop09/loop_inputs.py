"""Immutable input provenance for the new cohort. Use the original limits09 case builder."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import random
import sys

HERE=Path(__file__).resolve().parent
BASE=HERE.parent/"limits09"
sys.path.insert(0,str(BASE))
from limit_inputs import analyze,b,read,sha,save,variants,prepare,core
from limit_calls import obj,check

SEED=27091261


def digest(path):
    return sha(path.read_bytes().replace(b"\r\n",b"\n"))


def provenance():
    names=["loop_inputs.py","fresh_loop.py","sources.json","protocol.md","loop_flow.py"]
    names.extend("../limits09/"+p.name for p in BASE.glob("*.py") if not p.name.startswith("test_"))
    return {p:digest(HERE/p) for p in sorted(names)}


def check_inputs(root):
    archive=obj(root/"freeze.json")
    check(archive["seed"]==SEED and archive["loop"]==provenance(),"changed cohort or prior rules")
    check(archive["code"]==core() and len(archive["jobs"])==288,"base changed")
    return archive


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
    from fresh_loop import read_pairs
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
    save(root/"freeze.json",dict(seed=SEED,code=prior,loop=before,seal=sha(raw),jobs=jobs))
    check_inputs(root)
    print("sealed",len(inputs),len(jobs),sha((root/"freeze.json").read_bytes()))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("sources",type=Path)
    cli.add_argument("root",type=Path)
    args=cli.parse_args()
    freeze(args.sources,args.root)
