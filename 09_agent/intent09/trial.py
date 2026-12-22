"""Separate labels, simulated manufacturing evidence and model inputs."""
from pathlib import Path
import sys
import copy
import re
import math
from collections import Counter
from cosim import HERE,read,check,digest,save,models,refs,number,pack,version,parse_pair,serial,connectivity
from eagle_spice import quantity,points,change_contact,read_pair,line_key
from intent import stock,repair
from banks import generate,restore


def source(folder,i):
    d=read(HERE/"boards.json")[i]
    result={e:(folder/f"p{i}.{e}").read_bytes() for e in ("sch","brd")}
    check({e:digest(v) for e,v in result.items()}==d["files"],"wrong source")
    return result


def fingerprint(data):
    # Compare full XML semantics. Only contact/trace order, straight-line orientation
    # and numerical formatting of trace endpoints are immaterial.
    doc=parse_pair(data)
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
    info=refs(doc)
    rc=sorted(r for r,x in info.items() if x["kind"])
    def corrupt(selected,large):
        d=parse_pair(inputs)
        a,b,*_=connectivity(d)
        for r in selected:
            x=info[r]
            v=number(x["value"])
            target=(f"{v*(100 if large else 1.6):.9f}" if x["kind"]=="R" else
                    f"{v*1e9*(.001 if large else .3):.9f}")
            label=target.rstrip("0").rstrip(".")+("nF" if x["kind"]=="C" else "")
            check(number(label)!=v and a[r].get("value")==b[r].get("value"),"value injection failed")
            for obj in (a,b):
                obj[r].set("value",label)
        return serial(d)
    for r in rc:
        for large in [False,True]:
            yield info[r]["kind"]+("-large" if large else "-mild"),corrupt([r],large),["common:"+r]
    pair=sorted(rc,key=lambda r:digest(pack([index,"pair",r])))[:2]
    check(len(pair)==2,"expected two sites")
    yield "paired",corrupt(pair,False),["common:"+r for r in pair]
    for kind in ("value","missing","open","swap","gap","double"):
        work=parse_pair(inputs)
        parts,elements,nets,wanted,actual,pins=connectivity(work)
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


def seal(p):
    files=["boards.json","protocol.md","intent.py","cosim.py","banks.py","trial.py",
           "../spice09/simulator.py","../spice09/eagle_spice.py"]
    return dict(code={k:digest((HERE/k).read_bytes().replace(b"\r\n",b"\n")) for k in files},
                fixture=digest(pack(manifest(p/"frozen"))),simulator=version(),
                cases=len(list((p/"frozen"/"pairs").iterdir())))


def freeze(p):
    cards=models(p/"models")
    f=p/"frozen"
    f.mkdir()
    (f/"pairs").mkdir()
    labels={}
    for i,_ in enumerate(read(HERE/"boards.json")):
        raw=source(p/"sources",i)
        original=fingerprint(raw)
        inventory=stock(refs(parse_pair(raw)))
        for kind,data,sites in variants(raw,i):
            key=digest(data["sch"]+data["brd"])[:14]
            d=f/"pairs"/key
            d.mkdir()
            for ext,v in data.items():
                (d/("project."+ext)).write_bytes(v)
            save(d/"stock.json",inventory)
            labels[key]=dict(board=i,kind=kind,sites=sorted(sites),original=original)
    save(f/"truth.json",labels)
    print("pairs",len(labels),flush=True)
    examples=[]
    truth=[]
    for sample,label in generate(cards):
        examples.append(sample)
        truth.append(label)
    save(f/"banks.json",examples)
    save(f/"bank-truth.json",truth)
    stamp=seal(p)
    save(p/"seal.json",stamp)
    print(pack(stamp).decode())


def predict(p):
    f=p/"frozen"
    root=p/"predictions"
    root.mkdir()
    cards=models(p/"models")
    for i,d in enumerate(sorted((f/"pairs").iterdir())):
        raw=read_pair(d)
        for mode in ("blind","assisted"):
            out=root/d.name/mode
            out.mkdir(parents=True)
            inventory=read(d/"stock.json") if mode=="assisted" else None
            try:
                result=repair(raw,out/"output",cards,inventory)
            except Exception as exc:
                result={"failed":type(exc).__name__,"findings":{},"written":False}
                print(d.name,mode,str(exc)[:120],flush=True)
            save(out/"report.json",result)
        if i%20==0:
            print("predicted",i+1,flush=True)
    synthetic=[]
    for sample in read(f/"banks.json"):
        try:
            synthetic.append(restore(sample,cards))
        except Exception as exc:
            print("bank",str(exc)[:120],flush=True)
            synthetic.append(dict(failed=True,sites=[],fit=False,result=[]))
    save(root/"bank-results.json",synthetic)
    save(p/"prediction-seal.json",dict(sha=digest(pack(manifest(root)))))


def totals(rows):
    positives=[r for r in rows if r["sites"]]
    return dict(n=len(rows),positive=len(positives),correct=sum(r["correct"] for r in rows),
        detected=sum(r["detected"] for r in positives),sites=sum(len(r["sites"]) for r in positives),
        located=sum(r["located"] for r in positives),repaired=sum(r["fixed"] for r in positives),
        edited=sum(r["written"] for r in rows),errors=sum(r["failed"] for r in rows),
        cleanEdited=sum(r["written"] for r in rows if not r["sites"]))


def score(p):
    f=p/"frozen"
    root=p/"predictions"
    check(digest(pack(manifest(root)))==read(p/"prediction-seal.json")["sha"],"prediction drift")
    labels=read(f/"truth.json")
    rows=[]
    coverage={}
    for key,x in labels.items():
        for mode in ("blind","assisted"):
            out=root/key/mode
            r=read(out/"report.json")
            sites=x["sites"]
            found=sorted(r["findings"])
            changed=r["written"]
            failed=bool(r.get("failed"))
            equivalent=changed and fingerprint(read_pair(out/"output"))==x["original"]
            group="joint" if sites and sites[0].startswith("common:") else "layout" if sites else "control"
            rows.append(dict(key=key,board=x["board"],mode=mode,group=group,kind=x["kind"],
                sites=sites,found=found,correct=bool(sites)==bool(found) and not failed,
                detected=bool(found),located=len(set(sites)&set(found)),failed=failed,
                written=changed,fixed=equivalent and sites==found and not failed and not r["residual"]))
            if group=="control" and mode=="blind":
                sim=r.get("simulation",{})
                raw=read_pair(f/"pairs"/key)
                coverage[str(x["board"])]=dict(all=len(refs(parse_pair(raw))),used=len(sim.get("used",{})),
                    vendors=sum(v in ("BSS138","1N4148 family") for v in sim.get("used",{}).values()),
                    instances=sim.get("instances",{}),ports=len(sim.get("ports",[])),deck=sim.get("deck"))
    b=[]
    for x,y in zip(read(f/"bank-truth.json"),read(root/"bank-results.json"),strict=True):
        sites=x["sites"]
        found=y["sites"]
        failed=bool(y.get("failed"))
        b.append(dict(sites=sites,found=found,failed=failed,correct=bool(sites)==bool(found) and not failed,
            detected=bool(found),located=len(set(sites)&set(found)),written=y["fit"] and bool(found),
            fixed=y["fit"] and found==sites and y["result"]==x["clean"],fit=y["fit"]))
    result=dict(coverage=coverage,synthetic=dict(**totals(b),fit=sum(r["fit"] for r in b)),
                freeze=read(p/"seal.json"),predictions=read(p/"prediction-seal.json"),releaseReady=False)
    for mode in ("blind","assisted"):
        subset=[r for r in rows if r["mode"]==mode]
        result[mode]=dict(all=totals(subset))
        for field in ("group","kind","board"):
            result[mode][field]={str(k):totals([r for r in subset if r[field]==k])
                             for k in sorted(set(r[field] for r in subset))}
    return result,dict(pairs=rows,banks=b)


if __name__=="__main__":
    _,cmd,folder=sys.argv
    p=Path(folder).resolve()
    if cmd=="freeze":
        freeze(p)
    else:
        check(cmd in ("run","verify") and read(p/"seal.json")==seal(p),"trial drift")
        models(p/"models")
        if cmd=="run":
            predict(p)
        check(read(p/"seal.json")==seal(p),"post-run drift")
        report,details=score(p)
        if cmd=="run":
            save(p/"scored.json",details)
            save(p/"results.json",report)
        else:
            check(details==read(p/"scored.json") and report==read(p/"results.json"),"scores changed")
        print(report["synthetic"],report["blind"]["all"],report["assisted"]["all"])
