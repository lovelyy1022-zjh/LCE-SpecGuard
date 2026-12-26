"""Sealed, paired local experiment. Evaluate equivalence only after writing predictions."""
from pathlib import Path
import sys
from concurrent.futures import ProcessPoolExecutor
from collections import Counter
import os
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent / "function09"))
from trial import cases, motifs, MODELS, download
sys.path.insert(0,str(HERE.parent / "equiv09"))
from guard import review as previous
from reason import review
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
    files = ["boards.json","protocol.md","assess.py","reason.py"]
    for folder in ("equiv09","function09","recover09","power09","intent09","spice09"):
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
        for kind,pair,sites in cases(data,690+i):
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
            print("failure",path.name,arm,type(exc).__name__,str(exc)[:150],flush=True)
            y = dict(written=False,findings={},failed=True,reason=type(exc).__name__)
        save(out/(arm+".json"), y)


def run(root):
    out = root/"predictions"
    out.mkdir()
    with ProcessPoolExecutor(min(4,os.cpu_count() or 1)) as workers:
        for i,_ in enumerate(workers.map(predict_one,sorted((root/"inputs").iterdir()))):
            if i%10 == 0:
                print("predicted",i+1,flush=True)
    save(root/"outputs.json",dict(sha=digest(pack(manifest(out)))))


def group(rows):
    return dict(**total(rows),equivalent=sum(x["equivalent"] for x in rows),
                warningsOnly=sum(x["notes"] and not x["found"] for x in rows),
                allSites=sum(bool(r["sites"]) and r["found"]==r["sites"] for r in rows),
                falsePositives=sum(not r["sites"] and bool(r["found"]) for r in rows))


def grade_one(args):
    from symmetry import fair
    root,key,x = args
    path = root/"predictions"/key
    sites = x["sites"]
    category = ("control" if not sites else "multi" if len(sites)>1 else "loss"
                if sites[0].startswith("lost:") else "shared" if sites[0].startswith("common:") else "layout")
    original = source(root,x["board"])
    cache,results={},{}
    for arm in ("old","new"):
        y=read(path/(arm+".json"))
        found=sorted(y["findings"])
        failed=y.get("failed",False)
        written=y["written"]
        folder=path/arm
        check(written==folder.exists(),"persistence mismatch")
        strict=equivalent=False
        if written and sites and not failed:
            saved=read_pair(folder)
            h=digest(saved["sch"]+saved["brd"])
            if h not in cache:
                cache[h]=(fingerprint(saved)==x["gold"],fair(original,read_pair(root/"inputs"/key),saved))
            gold,equivalent=cache[h]
            strict=not y.get("provisional") and found==sites and not y["residual"] and gold
        row=dict(key=key,board=x["board"],kind=x["kind"],sites=sites,group=category,found=found,
                 correct=not failed and bool(sites)==bool(found),written=written,fixed=strict,
                 equivalent=equivalent,failed=failed,unique=x.get("unique",False),
                 notes=bool(y.get("advisory")),draft=bool(y.get("provisional") and written))
        if x["kind"]=="clean":
            refs=features(electrical_data(parse_pair(original)))
            used=y.get("simulation",{}).get("used",{})
            row["coverage"]=dict(used=len(used.keys() & refs.keys()),all=len(refs),models=dict(Counter(used.values())))
        results[arm]=row
    return results


def score(root):
    seal_out=read(root/"outputs.json")
    check(digest(pack(manifest(root/"predictions")))==seal_out["sha"],"prediction drift")
    summary=dict(seal=read(root/"seal.json"),predictions=seal_out)
    data={a:[] for a in ("old","new")}
    labels=read(root/"labels.json")
    with ProcessPoolExecutor(min(4,os.cpu_count() or 1)) as workers:
        for i,result in enumerate(workers.map(grade_one,((root,k,x) for k,x in labels.items()))):
            for arm,rows in data.items():
                rows.append(result[arm])
            if i%50==0:
                print("graded",i+1,flush=True)
    for arm,rows in data.items():
        s=summary[arm]=dict(all=group(rows))
        for field in ("board","kind","group"):
            s[field]={str(v):group([x for x in rows if x[field]==v]) for v in sorted({r[field] for r in rows})}
        s["unique"]=group([x for x in rows if x["unique"]])
        s["coverage"]={str(x["board"]):x["coverage"] for x in rows if x["kind"]=="clean"}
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
