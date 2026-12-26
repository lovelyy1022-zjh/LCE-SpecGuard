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
sys.path.insert(0,str(HERE.parent / "equiv09"))
sys.path.insert(0,str(HERE.parent / "net09"))
from decision import review
from reason import review as previous
from inspector import nominal, inspect
import re
from assess import grade_one as grade_pair, group
from bench import (save,read,read_pair,pack,models,version,total,check,digest,manifest,
                   fingerprint,parse_pair,electrical_data,features)
from residual import xy
from recover import number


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
    files = ["boards.json","protocol.md","experiment.py","anchors.py","decision.py","inspector.py","expanded.py"]
    for folder in ("net09","equiv09","function09","recover09","power09","intent09","spice09"):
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
        for kind,pair,sites in cases(data,1200+i):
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
                part=next(q for q in doc["sch"].findall(".//parts/part") if q.get("name")==ref)
                x=info[ref]
                coded=bool(nominal(x["kind"],x["device"]) or any(
                    re.search(r"\d+(?:\.\d+)?[kKmM]?(?:OHM|[pnuµ]F)",part.get(field,""),re.I)
                    for field in ("deviceset","device","technology")))
                label.update(generic=not coded and not label["fixedLibrary"],value=number(x["value"]),
                             symbol=xy(doc["sch"].find(f".//instance[@part='{ref}']")),
                             same=any(v["kind"]==x["kind"] and k!=ref and
                                      math.isclose(number(v["value"]),number(x["value"]))
                                      for k,v in info.items()))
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
        if arm=="old" and y["written"]:
            y["independent"]=inspect(raw,read_pair(out/arm),cards)
        save(out/(arm+".json"), y)


def run(root):
    out = root/"predictions"
    out.mkdir()
    with ProcessPoolExecutor(min(6,os.cpu_count() or 1)) as workers:
        for i,_ in enumerate(workers.map(predict_one,sorted((root/"inputs").iterdir()))):
            if i%10 == 0:
                print("predicted",i+1,flush=True)
    save(root/"outputs.json",dict(sha=digest(pack(manifest(out)))))


def grade_one(args):
    root,key,x=args
    rows=grade_pair(args)
    for arm,r in rows.items():
        y=read(root/"predictions"/key/(arm+".json"))
        a=y.get("acceptance",y.get("independent",{}))
        r["gate"]="block" if a.get("blocks") else "review" if a.get("concerns") else (
            "pass" if r["written"] else "none")
        r["addedModels"]=len(y.get("simulation",{}).get("added",{}))
        r["genericUnique"]=r["unique"] and x.get("generic",False)
        r["peer"]=x.get("same",False)
        slot=y.get("hypothesis",{})
        r["anchored"]=bool(r["genericUnique"] and slot.get("package")==x.get("package") and
                           slot.get("kind")==x["kind"][-1] and slot.get("brd") and
                           math.dist(slot["brd"],x["center"])<.0002 and
                           math.dist(slot["sch"],x["symbol"])<.0002)
        r["valueHit"]=bool(r["anchored"] and slot.get("value") and
                           math.isclose(number(slot["value"]),x["value"],rel_tol=1e-6))
    return rows


def additional(rows):
    out={}
    for subset,items in (("genericUnique",[r for r in rows if r["genericUnique"]]),
                         ("withoutPeer",[r for r in rows if r["genericUnique"] and not r["peer"]]),
                         ("withPeer",[r for r in rows if r["genericUnique"] and r["peer"]])):
        out[subset]=group(items)
        out[subset].update(anchored=sum(r["anchored"] for r in items),
                           valueHit=sum(r["valueHit"] for r in items))
    out["gate"]={k:group([r for r in rows if r["gate"]==k]) for k in ("pass","review","block","none")}
    return out


def score(root):
    seal_out=read(root/"outputs.json")
    check(digest(pack(manifest(root/"predictions")))==seal_out["sha"],"prediction drift")
    summary=dict(seal=read(root/"seal.json"),predictions=seal_out)
    data={a:[] for a in ("old","new")}
    labels=read(root/"labels.json")
    with ProcessPoolExecutor(min(6,os.cpu_count() or 1)) as workers:
        for i,result in enumerate(workers.map(grade_one,((root,k,x) for k,x in labels.items()))):
            for arm,rows in data.items():
                rows.append(result[arm])
            if i%50==0:
                print("graded",i+1,flush=True)
    for arm,rows in data.items():
        s=summary[arm]=dict(all=group(rows),**additional(rows))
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
