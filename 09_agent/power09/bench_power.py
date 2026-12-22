"""Freeze inputs and versioned comparisons before predictions. Score only after write-back."""
import sys
from pathlib import Path
import re
import csv
from collections import Counter
import math
import copy
from power import (HERE,MODELS,features,electrical_data,version,models,parse_pair,serial,connectivity,
                   read,save,digest,pack,check,number)
from versions import bom
from engine import repair
from arrays_power import samples,diagnose
from eagle_spice import quantity,points,line_key,change_contact,read_pair


def maps(doc):
    work=electrical_data(doc)
    updates=[(a,a.attrib.copy(),b.attrib) for a,b in zip(doc["sch"].iter(),work["sch"].iter(),strict=True)
             if a.attrib!=b.attrib]
    try:
        for node,_,new in updates:
            node.attrib=new
        return connectivity(doc)
    finally:
        for node,old,_ in updates:
            node.attrib=old


def fingerprint(data):
    # Compare full XML semantics. Only contact/trace order, straight-line orientation
    # and numerical formatting of trace endpoints are immaterial.
    doc=parse_pair(data)
    # Library placement order and pinref order do not define connectivity.
    for root in doc.values():
        for el in root.iter():
            if el.tag in ("parts","elements","instances","segment"):
                children=list(el)
                named=[x for x in children if x.tag in ("part","element","instance","pinref")]
                for x in named:
                    el.remove(x)
                for x in sorted(named,key=lambda v:sorted(v.attrib.items())):
                    el.append(x)
    signals={}
    for n in doc["brd"].findall(".//signals/signal"):
        children=[]
        for el in list(n):
            if el.tag=="wire" and not el.get("curve"):
                children.append(("wire",line_key(n.get("name"),el),
                    sorted((k,v) for k,v in el.attrib.items() if k not in ("x1","x2","y1","y2"))))
                n.remove(el)
            elif el.tag=="contactref":
                children.append(("contact",sorted(el.attrib.items())))
                n.remove(el)
        signals[n.get("name")]=sorted(children)
    for x in doc.values():
        for el in x.iter():
            if not (el.tail or "").strip():
                el.tail=None
            if not (el.text or "").strip():
                el.text=None
    return digest(serial(doc)["sch"]+serial(doc)["brd"]+pack(signals))


def variants(data,index):
    doc=parse_pair(data)
    inputs=serial(doc)
    yield "clean",inputs,[]
    info=features(electrical_data(doc))
    rc=sorted(r for r,x in info.items() if x["kind"])
    def corrupt(selected,large):
        d=parse_pair(inputs)
        a,b,*_=maps(d)
        for r in selected:
            x=info[r]
            v=number(x["value"])
            target=(f"{v*(47 if large else 2.1):.9f}" if x["kind"]=="R" else
                    f"{v*1e9*(.0033 if large else .47):.9f}")
            label=target.rstrip("0").rstrip(".")+("nF" if x["kind"]=="C" else "")
            check(number(label)!=v and a[r].get("value")==b[r].get("value"),"value injection failed")
            for obj in (a,b):
                obj[r].set("value",label)
        return serial(d)
    for r in rc:
        if info[r]["kind"]=="C":
            work=parse_pair(inputs)
            for ext,parent,child,key in [("sch","parts","part","name"),("sch","instances","instance","part"),
                 ("sch","segment","pinref","part"),("brd","elements","element","name"),
                 ("brd","signal","contactref","element")]:
                removed=0
                for node in work[ext].findall(".//"+parent):
                    for item in node.findall(child):
                        if item.get(key)==r:
                            node.remove(item)
                            removed+=1
                check(removed,"incomplete omission")
            yield "lost",serial(work),["lost:"+r]
        for large in [False,True]:
            yield info[r]["kind"]+("-large" if large else "-mild"),corrupt([r],large),["common:"+r]
    pair=sorted(rc,key=lambda r:digest(pack([index,"power-pair",r])))[:2]
    check(len(pair)==2,"expected two sites")
    yield "paired",corrupt(pair,False),["common:"+r for r in pair]
    for kind in ("value","missing","open","swap","gap","double"):
        work=parse_pair(inputs)
        parts,elements,nets,wanted,actual,pins=maps(work)
        def pick(items):
            return min(items,key=lambda v:digest(pack([index,kind,v])))
        connected=sorted({r for r,pad in wanted})
        def values(k):
            return [r for r in connected if re.fullmatch(k+"[0-9]+",r) and
                    quantity(parts[r].get("value")) and parts[r].get("value")==elements[r].get("value")]
        sites=[]
        omit=None
        if kind in ("value","double","missing"):
            omit=pick(values("R")+values("C"))
            e=elements[omit]
            if kind=="missing":
                work["brd"].find(".//elements").remove(e)
                sites.append("missing:"+omit)
            else:
                e.set("value","330" if omit.startswith('R') else "47nF")
                sites.append("value:"+omit)
        if kind in ("open","net","double"):
            r,pad=pick([(r,pad) for r,pad in wanted if r!=omit and len(actual[r,pad])==1])
            old,node=actual[r,pad][0]
            if kind=="open":
                nets[old].remove(node)
                sites.append("open:"+r+"."+pad)
            else:
                change_contact(nets,actual,r,pad,pick(set(nets)-{old}))
                sites.append("net:"+r+"."+pad)
        if kind=="swap":
            # Swap contacts of a multi-terminal device, not the ends of a resistor.
            opts=[(r,a,b) for r,a in wanted for s,b in wanted if r==s and a<b
                  and len(pins[r])>=3 and wanted[r,a]!=wanted[r,b] and
                  len(actual[r,a])==len(actual[r,b])==1]
            if not opts:
                continue
            r,a,b=pick(opts)
            change_contact(nets,actual,r,a,wanted[r,b])
            change_contact(nets,actual,r,b,wanted[r,a])
            sites.append("swap:"+r)
        if kind=="gap":
            opts=[]
            for net,node in nets.items():
                for j,w in enumerate(node.findall("wire")):
                    a,b=points(w)
                    if not w.get("curve") and w.get("layer") in ("1","16") and math.dist(a,b)>1 and (
                            a[0]==b[0] or a[1]==b[1]):
                        opts.append((net,j))
            if not opts:
                continue
            net,j=pick(opts)
            node=nets[net]
            w=node.findall("wire")[j]
            u=copy.deepcopy(w)
            a,b=points(w)
            axis="x" if a[1]==b[1] else "y"
            x,y=(float(w.get(axis+s)) for s in "12")
            gap=math.copysign(.09,y-x)
            w.set(axis+"2",str(round((x+y)/2-gap,6)))
            u.set(axis+"1",str(round((x+y)/2+gap,6)))
            node.append(u)
            sites.append("gap:"+net)
        altered=serial(work)
        check(sites and fingerprint(inputs)!=fingerprint(altered),"ineffective intervention")
        yield kind,altered,sites


def manifest(p):
    return {x.relative_to(p).as_posix():digest(x.read_bytes()) for x in sorted(p.rglob("*")) if x.is_file()}


def source(p,i,history=False):
    entry=read(HERE/"boards.json")[i]
    if history:
        entry=entry["history"]
    pair={e:(p/"sources"/f"{'h' if history else 'p'}{i}.{e}").read_bytes() for e in ("sch","brd")}
    check(entry["files"]=={k:digest(v) for k,v in pair.items()},"version mismatch")
    return pair


def seal(p):
    files=["power.py","versions.py","engine.py","arrays_power.py","bench_power.py","protocol.md","boards.json",
           "../intent09/cosim.py","../intent09/intent.py","../spice09/eagle_spice.py","../spice09/simulator.py"]
    return dict(inputs=digest(pack(manifest(p/"frozen"))),sources=digest(pack(manifest(p/"sources"))),
        code={f:digest((HERE/f).read_bytes().replace(b"\r\n",b"\n")) for f in files},models=MODELS,
        simulator=version(),cases=len(list((p/"frozen/pairs").iterdir())))


def freeze(p):
    models(p/"models")
    f=p/"frozen"
    (f/"pairs").mkdir(parents=True)
    labels={}
    releases=[]
    for i,b in enumerate(read(HERE/"boards.json")):
        data=source(p,i)
        source(p,i,True)
        check(b["commit"]!=b["history"]["commit"],"same revision")
        info=features(electrical_data(parse_pair(data)))
        csvfile=f/f"{i}.csv"
        with csvfile.open("x",newline="",encoding="utf-8") as stream:
            w=csv.writer(stream)
            w.writerow(["Designator","Footprint","Value","Quantity"])
            for r,x in info.items():
                if x["kind"]:
                    w.writerow([r,x["pkg"],x["value"],1])
        releases.append(dict(project=b["repo"],revision=b["commit"],sha256=digest(csvfile.read_bytes())))
        gold=fingerprint(data)
        for kind,pair,sites in variants(data,i):
            key=digest(pair["sch"]+pair["brd"])[:16]
            check((gold!=fingerprint(pair))==bool(sites),"ineffective injection")
            dest=f/"pairs"/key
            dest.mkdir()
            for k,v in pair.items():
                (dest/("project."+k)).write_bytes(v)
            labels[key]=dict(board=i,kind=kind,sites=sorted(sites),gold=gold)
        print("pairs",i,len(labels),flush=True)
    save(f/"releases.json",releases)
    save(f/"index.json",{k:x["board"] for k,x in labels.items()})
    save(f/"labels.json",labels)
    rows,truth=zip(*samples())
    save(f/"arrays.json",rows)
    save(f/"truth.json",truth)
    stamp=seal(p)
    save(p/"seal.json",stamp)
    print(stamp["inputs"])


def evidence(p,i):
    b=read(HERE/"boards.json")[i]
    release=read(p/"frozen/releases.json")[i]
    items=bom(p/f"frozen/{i}.csv",release,b["repo"],b["commit"])
    return items,electrical_data(parse_pair(source(p,i,True)))


def predict(p):
    f=p/"frozen"
    out=p/"predictions"
    out.mkdir()
    cards=models(p/"models")
    # No evidence file or prior-revision objects are loaded in the first pass.
    for arm in ("blind","versioned"):
        known={}
        if arm=="versioned":
            index=read(f/"index.json")
            known={i:evidence(p,i) for i in set(index.values())}
        for n,d in enumerate(sorted((f/"pairs").iterdir())):
            target=out/arm/d.name
            target.mkdir(parents=True)
            try:
                result=repair(read_pair(d),target/"saved",cards,known[index[d.name]] if known else None)
            except Exception as exc:
                print(arm,d.name,type(exc).__name__,str(exc)[:120],flush=True)
                result=dict(findings={},failed=True,written=False)
            save(target/"report.json",result)
            if n%25==0:
                print(arm,n+1,flush=True)
    tests=[]
    for rows in read(f/"arrays.json"):
        try:
            tests.append(diagnose(rows,cards))
        except Exception as exc:
            print("array error",str(exc)[:150])
            tests.append(dict(sites=[],rows=rows,failed=True))
    save(out/"bank.json",tests)
    save(p/"prediction-seal.json",dict(sha=digest(pack(manifest(out)))))


def totals(rows):
    bad=[x for x in rows if x["sites"]]
    return dict(n=len(rows),positive=len(bad),correct=sum(x["correct"] for x in rows),
        detected=sum(bool(x["found"]) for x in bad),located=sum(len(set(x["sites"])&set(x["found"])) for x in bad),
        sites=sum(len(x["sites"]) for x in bad),fixed=sum(x["fixed"] for x in bad),
        failed=sum(x["failed"] for x in rows),incorrectWrites=sum(x["written"] and not x["fixed"] for x in rows))


def grade(p):
    f=p/"frozen"
    root=p/"predictions"
    check(digest(pack(manifest(root)))==read(p/"prediction-seal.json")["sha"],"predictions changed")
    detail={}
    summary=dict(seal=read(p/"seal.json"),predictions=read(p/"prediction-seal.json"),coverage={},releaseReady=False)
    for arm in ("blind","versioned"):
        rows=[]
        for key,x in read(f/"labels.json").items():
            path=root/arm/key
            y=read(path/"report.json")
            sites=x["sites"]
            found=sorted(y["findings"])
            failed=y.get("failed",False)
            fixed=y["written"] and not y["residual"] and sites==found and fingerprint(read_pair(path/"saved"))==x["gold"]
            group=("control" if not sites else "lost" if x["kind"]=="lost" else
                   "both" if sites[0].startswith("common:") else "layout")
            rows.append(dict(key=key,board=x["board"],kind=x["kind"],group=group,sites=sites,found=found,
                failed=failed,correct=not failed and bool(sites)==bool(found),written=y["written"],fixed=fixed))
            if arm=="blind" and group=="control":
                sim=y.get("sim",{})
                summary["coverage"][str(x["board"])]=dict(used=len(sim.get("used",{})),
                    total=len(features(electrical_data(parse_pair(read_pair(f/"pairs"/key))))),
                    vendors=sum(v in ("BSS138","1N4148 family") for v in sim.get("used",{}).values()),
                    elements=dict(Counter(sim.get("used",{}).values())),rails=len(y.get("pdn",{})),deck=sim.get("deck"))
        detail[arm]=rows
        summary[arm]=dict(all=totals(rows))
        for field in ("group","board","kind"):
            summary[arm][field]={str(v):totals([r for r in rows if r[field]==v]) for v in sorted({r[field] for r in rows})}
    rows=[]
    for y,x in zip(read(root/"bank.json"),read(f/"truth.json"),strict=True):
        sites,found=x["sites"],y["sites"]
        failed=y.get("failed",False)
        rows.append(dict(sites=sites,found=found,failed=failed,correct=not failed and bool(sites)==bool(found),
           written=bool(found) and not y["after"]["bad"],fixed=not failed and sites==found and
           y["rows"]==x["clean"] and not y["after"]["bad"]))
    summary["arrays"]=totals(rows)
    detail["arrays"]=rows
    return summary,detail


if __name__=="__main__":
    _,mode,folder=sys.argv
    p=Path(folder).resolve()
    if mode=="freeze":
        freeze(p)
    else:
        models(p/"models")
        check(mode in ("run","verify") and seal(p)==read(p/"seal.json"),"input drift")
        if mode=="run":
            predict(p)
        summary,detail=grade(p)
        check(seal(p)==read(p/"seal.json"),"post-run drift")
        if mode=="run":
            save(p/"results.json",summary)
            save(p/"scored.json",detail)
        else:
            check(summary==read(p/"results.json") and detail==read(p/"scored.json"),"score drift")
        for arm in ("blind","versioned"):
            print(arm,summary[arm]["all"])
        print("arrays",summary["arrays"])
