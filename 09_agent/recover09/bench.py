"""All labels and full originals are kept outside the prediction API."""
from pathlib import Path
import sys
import copy
from collections import Counter
from recover import (HERE,models,read,digest,features,parse_pair,serial,electrical_data,
                     number,check,pack,review)
from simulator import save,version
from intent import library
from guard_power import review as previous
from bench_power import fingerprint,maps,manifest
from eagle_spice import read_pair,points,change_contact
import math


def remove(d,r):
    for ext,parent,child,key in [("sch","parts","part","name"),("sch","instances","instance","part"),
            ("sch","segment","pinref","part"),("brd","elements","element","name"),("brd","signal","contactref","element")]:
        count=0
        for node in d[ext].findall(".//"+parent):
            for el in node.findall(child):
                if el.get(key)==r:
                    node.remove(el)
                    count+=1
        check(count>0,"incomplete deletion")


def variants(pair,i):
    doc=parse_pair(pair)
    info=features(electrical_data(doc))
    rc=[r for r,x in info.items() if x["kind"] and len(x["nodes"])==2]
    def ordered(items,salt):
        return sorted(items,key=lambda k:digest(pack([i,salt,k,90271])))
    def values(d,updates):
        a,b,*_=maps(d)
        for r,v in updates.items():
            check(number(a[r].get("value"))!=number(v),"no change")
            for obj in (a,b):
                obj[r].set("value",v)
    def altered(r,large):
        value=number(info[r]["value"])
        if info[r]["kind"]=="C":
            return f"{value*1e9*(.02 if large else .39):.7f}".rstrip("0").rstrip(".")+"nF"
        return f"{value*(32 if large else 2.4):.5f}".rstrip("0").rstrip(".")
    yield "clean",serial(doc),[]
    # Prescribed intentional differences. No simulation-derived ground truth.
    for kind in ("R","C"):
        slots=ordered([r for r in rc if info[r]["kind"]==kind],"values")
        generic=[r for r in slots if not library(info[r])]
        if generic:
            for j,v in enumerate((("680","3300","47000") if kind=="R" else ("47nF","470nF","4.7uF"))):
                r=generic[j%len(generic)]
                if number(v)==number(info[r]["value"]):
                    continue
                d=copy.deepcopy(doc)
                values(d,{r:v})
                yield "atypical",serial(d),[]
        for r in slots:
            d=copy.deepcopy(doc)
            remove(d,r)
            yield "lost"+kind,serial(d),["lost:"+r]
        for r in slots[:3]:
            for large in (False,True):
                d=copy.deepcopy(doc)
                values(d,{r:altered(r,large)})
                yield "common"+kind,serial(d),["common:"+r]
    for j in range(2):
        d=copy.deepcopy(doc)
        pick=ordered(rc,"pair"+str(j))[:2]
        values(d,{r:altered(r,j==1) for r in pick})
        yield "two-values",serial(d),["common:"+r for r in pick]
    for mode in ("value","open","swap","gap","value-open","common-open","lost-open"):
        d=copy.deepcopy(doc)
        r=ordered(rc,mode)[0]
        a,b,nets,wanted,actual,pins=maps(d)
        sites=[]
        if mode in ("value","value-open"):
            b[r].set("value",altered(r,False))
            sites.append("value:"+r)
        if mode=="common-open":
            values(d,{r:altered(r,True)})
            sites.append("common:"+r)
        if mode.endswith("open"):
            u,pad=ordered([(u,pad) for u,pad in wanted if u!=r and len(actual[u,pad])==1],mode)[0]
            net,node=actual[u,pad][0]
            nets[net].remove(node)
            sites.append("open:"+u+"."+pad)
        if mode=="lost-open":
            remove(d,r)
            sites.append("lost:"+r)
        if mode=="swap":
            opts=[(u,x,y) for u,x in wanted for v,y in wanted if u==v and x<y and len(pins[u])>=3
                  and len(actual[u,x])==len(actual[u,y])==1 and wanted[u,x]!=wanted[u,y]]
            if not opts:
                continue
            u,x,y=ordered(opts,mode)[0]
            change_contact(nets,actual,u,x,wanted[u,y])
            change_contact(nets,actual,u,y,wanted[u,x])
            sites.append("swap:"+u)
        if mode=="gap":
            opts=[]
            for name,sig in nets.items():
                for k,w in enumerate(sig.findall("wire")):
                    start,end=points(w)
                    if w.get("layer") in ("1","16") and not w.get("curve") and math.dist(start,end)>1 and (
                            start[0]==end[0] or start[1]==end[1]):
                        opts.append((name,k))
            if not opts:
                continue
            name,k=ordered(opts,mode)[0]
            wire=nets[name].findall("wire")[k]
            tail=copy.deepcopy(wire)
            p,q=points(wire)
            axis="x" if p[1]==q[1] else "y"
            m,n=[float(wire.get(axis+s)) for s in "12"]
            delta=math.copysign(.08,n-m)
            wire.set(axis+"2",str(round((m+n)/2-delta,6)))
            tail.set(axis+"1",str(round((m+n)/2+delta,6)))
            nets[name].append(tail)
            sites.append("gap:"+name)
        yield mode,serial(d),sites


def stamp(root):
    files=["boards.json","protocol.md","recover.py","residual.py","bench.py","../power09/power.py",
           "../power09/guard_power.py","../power09/engine.py","../power09/bench_power.py","../intent09/cosim.py",
           "../intent09/intent.py","../spice09/eagle_spice.py","../spice09/simulator.py"]
    return dict(simulator=version(),code={f:digest((HERE/f).read_bytes().replace(b"\r\n",b"\n")) for f in files},
        inputs=digest(pack(manifest(root/"inputs"))),labels=digest((root/"labels.json").read_bytes()),
        count=len(list((root/"inputs").iterdir())))


def freeze(root):
    (root/"inputs").mkdir()
    labels={}
    for i,b in enumerate(read(HERE/"boards.json")):
        data={e:(root/"sources"/f"p{i}.{e}").read_bytes() for e in ("sch","brd")}
        check({e:digest(v) for e,v in data.items()}==b["files"],"source mismatch")
        original=fingerprint(data)
        for kind,pair,sites in variants(data,i):
            key=digest(pair["sch"]+pair["brd"])[:16]
            dest=root/"inputs"/key
            dest.mkdir()
            for e,v in pair.items():
                (dest/("project."+e)).write_bytes(v)
            labels[key]=dict(board=i,kind=kind,sites=sorted(sites),gold=original if sites else fingerprint(pair))
        print(i,len(labels),flush=True)
    save(root/"labels.json",labels)
    save(root/"seal.json",stamp(root))


def predict(root,cards):
    out=root/"predictions"
    out.mkdir()
    for i,path in enumerate(sorted((root/"inputs").iterdir())):
        raw=read_pair(path)
        for arm,fn in [("baseline",previous),("candidate",review)]:
            folder=out/arm/path.name
            folder.mkdir(parents=True)
            try:
                y=fn(raw,cards,dest=folder/"saved")
            except Exception as exc:
                print("failed",path.name,arm,type(exc).__name__,str(exc)[:120],flush=True)
                y=dict(failed=True,findings={},written=False)
            save(folder/"report.json",y)
        if i%25==0:
            print(i+1,flush=True)
    save(root/"prediction-seal.json",dict(sha=digest(pack(manifest(out)))))


def total(rows):
    return dict(n=len(rows),positive=sum(bool(r["sites"]) for r in rows),
        correct=sum(r["correct"] for r in rows),detected=sum(bool(r["sites"] and r["found"]) for r in rows),
        points=sum(len(r["sites"]) for r in rows),located=sum(len(set(r["sites"])&set(r["found"])) for r in rows),
        fixed=sum(r["fixed"] for r in rows),written=sum(r["written"] for r in rows),
        cleanWrites=sum(r["written"] and not r["sites"] for r in rows),failed=sum(r["failed"] for r in rows))


def score(root):
    labels=read(root/"labels.json")
    seal=read(root/"prediction-seal.json")
    check(seal["sha"]==digest(pack(manifest(root/"predictions"))),"prediction drift")
    summary=dict(seal=read(root/"seal.json"),predictions=seal,coverage={},releaseReady=False)
    detail={}
    for arm in ("baseline","candidate"):
        rows=[]
        for key,x in labels.items():
            path=root/"predictions"/arm/key
            y=read(path/"report.json")
            found=sorted(y["findings"])
            sites=x["sites"]
            failed=y.get("failed",False)
            wrote=y["written"]
            fixed=bool(sites) and wrote and not failed and sites==found and not y["residual"] and (
                fingerprint(read_pair(path/"saved"))==x["gold"])
            group=("control" if not sites else "multi" if len(sites)>1 else "loss" if sites[0].startswith("lost:")
                   else "shared" if sites[0].startswith("common:") else "layout")
            rows.append(dict(key=key,board=x["board"],kind=x["kind"],group=group,sites=sites,found=found,
                correct=not failed and bool(sites)==bool(found),fixed=fixed,failed=failed,written=wrote))
            if arm=="candidate" and x["kind"]=="clean":
                sim=y.get("simulation",{})
                summary["coverage"][str(x["board"])]=dict(used=len(sim.get("used",{})),all=y.get("connected",0),
                    models=dict(Counter(sim.get("used",{}).values())),rails=len(y.get("loads",{})))
        detail[arm]=rows
        summary[arm]=dict(all=total(rows))
        for field in ("board","kind","group"):
            summary[arm][field]={str(v):total([x for x in rows if x[field]==v]) for v in sorted({x[field] for x in rows})}
    return summary,detail


if __name__=="__main__":
    _,mode,folder=sys.argv
    root=Path(folder).resolve()
    cards=models(root/"models")
    if mode=="freeze":
        freeze(root)
    else:
        check(mode in ("run","verify") and stamp(root)==read(root/"seal.json"),"trial drift")
        if mode=="run":
            predict(root,cards)
        summary,detail=score(root)
        check(stamp(root)==read(root/"seal.json"),"input drift")
        if mode=="run":
            save(root/"results.json",summary)
            save(root/"scored.json",detail)
        else:
            check(summary==read(root/"results.json") and detail==read(root/"scored.json"),"score drift")
        print(summary["baseline"]["all"],summary["candidate"]["all"])
