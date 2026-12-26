"""Independent source freeze and extended per-project cases. Does not call a model."""
from pathlib import Path
import random
import argparse
import sys
from hashlib import sha256

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent),str(HERE.parent/"field09"),str(HERE.parent/"reblind09")]
from field09 import blind as b
from field_run import save,sha,read,analyze,payload

from prepare_new import variants
from concurrent.futures import ProcessPoolExecutor


SEED = 821063


def core():
    names = ["fresh_inverse.py","sources.json","freeze_inverse.py","meter.py","protocol.md",
             "../graph09/reason72.py","../../src/lce_specguard/field_constraints.py",
             "../../src/lce_specguard/branch_checks.py"]
    for sub in ("reblind09","field09","witness09","net09","equiv09","function09","recover09","power09","intent09","spice09"):
        names.extend("../"+sub+"/"+p.name for p in sorted((HERE.parent/sub).glob("*.py"))
                     if not p.name.startswith("test_"))
    return {n:sha((HERE/n).read_bytes().replace(b"\r\n",b"\n")) for n in names}


def inject(pairs,workspace):
    workspace.mkdir(parents=True,exist_ok=False)
    manifest = dict(seed=SEED,originals={},cases={})
    seen=set()
    for board,pair in sorted(pairs.items()):
        doc=b._parse(pair)
        origin=sha(b._pack([sha(pair[k]) for k in b._EXT]))
        manifest["originals"][origin]=b._write_pair(workspace/"truth"/"originals"/origin,pair)
        for group,kind,trial,sites,fixed in variants(doc,b._targets(doc),random.Random(f"{SEED}:{origin}")):
            data=b._serialize(trial)
            key=sha(b._pack([sha(data[k]) for k in b._EXT]))[:24]
            if key in seen:
                raise ValueError("duplicate source")
            seen.add(key)
            manifest["cases"][key]=dict(board=board,origin=origin,kind=kind,group=group,
                sites=sites,repaired=fixed,files=b._write_pair(workspace/"inbox"/key,data))
    raw=b._pack(manifest)
    seal=sha(raw)
    (workspace/"truth"/"manifest.json").write_bytes(raw)
    (workspace/"truth"/"seal.sha256").write_text(seal,encoding="ascii")
    return seal


def prepare(path):
    data=read(path)
    raw=payload(analyze(data)[0])
    with (path.parents[1]/"first-requests"/path.name).open("xb") as f:
        f.write(raw)
    return path.name,dict(request=sha(raw),files={k:sha(v) for k,v in data.items()})


def freeze(sources,root):
    from fresh_inverse import read_pairs
    originals = read_pairs(sources)
    if len(originals)!=12:
        raise ValueError("requires 12 new paired boards")
    stamp=core()
    seal=inject(originals,root)
    jobs={}
    requests=root/"first-requests"
    requests.mkdir()
    with ProcessPoolExecutor(max_workers=4) as pool:
        for key,row in pool.map(prepare,sorted((root/"inbox").iterdir())):
            jobs[key]=row
            if len(jobs)%40==0:
                print("prepared",len(jobs),flush=True)
    if stamp!=core() or len(jobs)!=len(originals)*20:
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
