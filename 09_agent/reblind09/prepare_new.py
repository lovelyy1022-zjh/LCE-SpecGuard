"""Independent source freeze and extended per-project cases. Does not call a model."""
from pathlib import Path
from copy import deepcopy
import random
import argparse
import json
import sys
from hashlib import sha256
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent),str(HERE.parent/"field09")]
from field09 import blind as b
from field_run import save,sha,read,analyze,payload

SEED = 530927


def variants(doc,refs,rng):
    if len(refs)<4:
        raise ValueError("at least four eligible passives required")
    removed = set()
    for row in b._variants(doc,refs,rng):
        if row[1]=="lost":
            removed.add(row[3][0][5:])
        yield row
    for ref in rng.sample(sorted(set(refs)-removed),2):
        changed = deepcopy(doc)
        yield "main","lost",changed,[b._inject(changed,ref,"lost",rng)],None
    for secondary in ("value","open"):
        a,r = rng.sample(refs,2)
        changed = deepcopy(doc)
        removed = b._inject(changed,a,"lost",rng)
        if secondary=="value":
            change = b._inject(changed,r,"value",rng)
            yield "main","lost-value",changed,[removed,change],None
        else:
            # Apply and undo exactly one contact intervention, leaving a dual loss.
            signals = changed["brd"].find("./drawing/board/signals")
            signals[:]=list(reversed(signals))
            _,net,pin = rng.choice(b._objects(changed)[2][r])
            j = list(net).index(pin)
            net.remove(pin)
            net.insert(j,pin)
            yield "residual","lost",changed,[removed],"open:"+r+"."+pin.get("pad")


def core():
    names = ["fresh_sources.py","sources.json","prepare_new.py","first.py","protocol.md",
             "../graph09/reason72.py","../../src/lce_specguard/field_constraints.py",
             "../../src/lce_specguard/branch_checks.py"]
    for sub in ("field09","witness09","net09","equiv09","function09","recover09","power09","intent09","spice09"):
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


def freeze(sources,root):
    from fresh_sources import read_pairs
    originals = read_pairs(sources)
    stamp=core()
    seal=inject(originals,root)
    jobs={}
    requests=root/"first-requests"
    requests.mkdir()
    for path in sorted((root/"inbox").iterdir()):
        data=read(path)
        facts,parts,doc=analyze(data)
        raw=payload(facts)
        (requests/path.name).write_bytes(raw)
        jobs[path.name]=dict(request=sha(raw),files={k:sha(v) for k,v in data.items()})
        if len(jobs)%32==0:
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
