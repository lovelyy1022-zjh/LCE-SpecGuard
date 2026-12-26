"""Sealed, paired local experiment. Evaluate equivalence only after writing predictions."""
from pathlib import Path
import sys
from concurrent.futures import ProcessPoolExecutor
from collections import Counter
import math
import os
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent / "function09"))
from trial import cases, motifs, MODELS, download
from guard import review
from functional import review as previous
from preview import propose
from bench import (save,read,read_pair,pack,models,version,total,check,digest,manifest,
                   fingerprint,parse_pair,electrical_data,features)
from residual import xy


def fetch(root):
    root.mkdir()
    (root/"sources").mkdir()
    (root/"models").mkdir()
    for name,sha in MODELS.items():
        download("https://www.onsemi.com/download/models/lib/"+name+".lib",root/"models"/name,sha)
    for i,board in enumerate(read(HERE/"boards.json")):
        base = "https://raw.githubusercontent.com/{repo}/{commit}/".format(**board)
        for k,sha in board["files"].items():
            download(base+quote(board["stem"]+"."+k),root/"sources"/f"p{i}.{k}",sha)


def source(root,i):
    return {k:(root/"sources"/f"p{i}.{k}").read_bytes() for k in ("sch","brd")}


def seal(root):
    files = ["boards.json","protocol.md","paired.py","guard.py","planesense.py","equivalence.py"]
    for folder in ("function09","recover09","power09","intent09","spice09"):
        files.extend("../"+folder+"/"+p.name for p in sorted((HERE.parent/folder).glob("*.py"))
                     if not p.name.startswith("test_"))
    return dict(code={f:digest((HERE/f).read_bytes().replace(b"\r\n",b"\n")) for f in files},
                simulator=version(), labels=digest((root/"labels.json").read_bytes()),
                cases=len(list((root/"inputs").iterdir())),
                **{k:digest(pack(manifest(root/k))) for k in ("sources","models","inputs")})


def freeze(root):
    (root/"inputs").mkdir()
    labels = {}
    for i,board in enumerate(read(HERE/"boards.json")):
        data = source(root,i)
        check({k:digest(v) for k,v in data.items()} == board["files"], "source drift")
        doc = parse_pair(data)
        info = features(electrical_data(doc))
        subset = motifs(info)
        original = fingerprint(data)
        for kind,pair,sites in cases(data,420+i):
            key = digest(pair["sch"]+pair["brd"])[:20]
            folder = root/"inputs"/key
            folder.mkdir()
            for k,v in pair.items():
                (folder/("project."+k)).write_bytes(v)
            label = dict(board=i,kind=kind,sites=sorted(sites),gold=original if sites else fingerprint(pair))
            if kind in ("lostR","lostC"):
                ref = sites[0][5:]
                label.update(subset[ref],center=xy(doc["brd"].find(f".//elements/element[@name='{ref}']")),
                             package=info[ref]["pkg"])
            labels[key] = label
        print("board",i,len(labels),flush=True)
    save(root/"labels.json",labels)
    save(root/"seal.json",seal(root))


def predict_one(path):
    root = path.parent.parent
    cards = models(root/"models")
    raw = read_pair(path)
    out = root/"predictions"/path.name
    out.mkdir()
    for arm,fn in (("old",previous),("new",review)):
        try:
            y = fn(dict(raw),cards,dest=out/arm)
        except Exception as exc:
            y = dict(written=False,findings={},failed=True,reason=type(exc).__name__)
        save(out/(arm+".json"), y)
        if arm=="old" and not y["written"] and y.get("slots"):
            try:
                extra = propose(dict(raw),cards,out/"preview")
            except Exception as exc:
                extra = dict(failed=True,reason=type(exc).__name__)
            save(out/"preview.json",extra)


def run(root):
    out = root/"predictions"
    out.mkdir()
    with ProcessPoolExecutor(min(3,os.cpu_count() or 1)) as workers:
        for i,_ in enumerate(workers.map(predict_one,sorted((root/"inputs").iterdir()))):
            if i%10 == 0:
                print("predicted",i+1,flush=True)
    save(root/"outputs.json",dict(sha=digest(pack(manifest(out)))))


def group(rows):
    return dict(**total(rows),equivalent=sum(x["equivalent"] for x in rows),
                drafts=sum(x["draft"] for x in rows),planeCases=sum(x["plane"] for x in rows),
                planeMatches=sum(x["match"] for x in rows))


def score(root):
    from equivalence import equivalent
    seal_out = read(root/"outputs.json")
    check(digest(pack(manifest(root/"predictions"))) == seal_out["sha"],"prediction drift")
    summary = dict(seal=read(root/"seal.json"),predictions=seal_out,coverage={})
    data = {a:[] for a in ("old","optIn","new")}
    originals = {i:source(root,i) for i,_ in enumerate(read(HERE/"boards.json"))}
    for key,x in read(root/"labels.json").items():
        path = root/"predictions"/key
        sites = x["sites"]
        category = ("control" if not sites else "multi" if len(sites)>1 else "loss"
                    if sites[0].startswith("lost:") else "shared" if sites[0].startswith("common:") else "layout")
        for arm in data:
            if arm=="optIn" and not (path/"preview").exists():
                row = data["old"][-1].copy()
                if (path/"preview.json").exists() and (read(path/"preview.json") or {}).get("failed"):
                    row.update(failed=True,correct=False)
                data[arm].append(row)
                continue
            y = read(path/("old.json" if arm=="optIn" else arm+".json"))
            found = sorted(y["findings"])
            failed = y.get("failed",False)
            written = y["written"] or arm=="optIn"
            folder = path/("preview" if arm=="optIn" else arm)
            check(written == folder.exists(),"persistence mismatch")
            draft = arm=="optIn" or bool(y.get("provisional") and written)
            fixed = eq = False
            if written and sites and not failed:
                saved = read_pair(folder)
                fixed = not draft and found == sites and not y["residual"] and fingerprint(saved) == x["gold"]
                eq = equivalent(originals[x["board"]],saved)
            if x["kind"]=="clean":
                refs = features(electrical_data(parse_pair(originals[x["board"]])))
                used = y.get("simulation",{}).get("used",{})
                summary["coverage"].setdefault(arm,{})[str(x["board"])] = dict(
                    used=len(used.keys() & refs.keys()),all=len(refs),models=dict(Counter(used.values())))
            planes = y.get("planes",[])
            hit = "center" in x and any(math.dist(x["center"],s["center"]) < .0002 and
                                         s["package"]==x["package"] for s in planes)
            data[arm].append(dict(key=key,kind=x["kind"],board=x["board"],group=category,
                sites=sites,found=found,written=written,failed=failed,fixed=fixed,equivalent=eq,draft=draft,
                correct=not failed and bool(found)==bool(sites),plane=bool(planes),match=hit,
                unique=x.get("unique",False),isolated=x.get("isolated",False),library=x.get("fixedLibrary",False)))
    for arm,rows in data.items():
        s = summary[arm] = dict(all=group(rows))
        for field in ("group","board","kind"):
            s[field] = {str(v):group([x for x in rows if x[field]==v]) for v in sorted({r[field] for r in rows})}
        s["unique"] = group([x for x in rows if x["unique"]])
        s["isolated"] = group([x for x in rows if x["isolated"]])
        s["genericUnique"] = group([x for x in rows if x["unique"] and not x["library"]])
    return summary,data


if __name__=="__main__":
    _,mode,work = sys.argv
    root = Path(work).resolve()
    if mode=="fetch":
        fetch(root)
    elif mode=="freeze":
        freeze(root)
    else:
        check(mode in ("run","verify") and seal(root)==read(root/"seal.json"),"input drift")
        if mode=="run":
            run(root)
        summary,data = score(root)
        check(seal(root)==read(root/"seal.json"),"input drift")
        if mode=="run":
            save(root/"results.json",summary)
            save(root/"scored.json",data)
        else:
            check(read(root/"results.json")==summary and read(root/"scored.json")==data,"score drift")
        for arm in data:
            print(arm,summary[arm]["all"])
