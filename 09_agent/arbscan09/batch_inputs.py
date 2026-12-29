"""Fresh holdout, with the exact sampling and masked packet generator of 62051e7."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
PREVIOUS=HERE.parent/"independent09"
sys.path.insert(0,str(PREVIOUS))
from trial_inputs import (b, analyze, read, check, save, obj, sha, digest, SEED, core,
                           inject, prepare, packets, provenance as previous_files)


def provenance():
    files={"../independent09/"+f:v for f,v in previous_files().items()}
    for p in PREVIOUS.glob("*.py"):
        if not p.name.startswith("test_"):
            files["../independent09/"+p.name]=digest(p)
    for name in ["batch_inputs.py","batch_flow.py","fresh_arbscan.py","sources.json","protocol.md"]:
        files[name]=digest(HERE/name)
    return files


def check_inputs(root):
    archive=obj(root/"freeze.json")
    check(archive["seed"]==SEED and archive["pair"]==provenance(),"changed cohort or prior rules")
    check(archive["code"]==core() and len(archive["jobs"])==288,"base changed")
    return archive


def freeze(sources,root):
    from fresh_arbscan import read_pairs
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
