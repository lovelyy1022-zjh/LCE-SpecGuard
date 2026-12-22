"""Inputs and hidden labels are written separately before any ngspice prediction."""
from pathlib import Path
import sys
from collections import Counter
from simulator import HERE,pack,check,save,read,digest,version
from switches import generate,solve_switch,grade_switch,readout,ok
from eagle_spice import (parse_pair,serial,connectivity,quantity,points,change_contact,
                          read_pair,repair,examine,line_key,ET,math,re,copy)


def code():
    return {k:digest((HERE/k).read_bytes()) for k in
            ["boards.json","protocol.md","simulator.py","switches.py","eagle_spice.py","trial_spice.py"]}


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
    for kind in ("value","missing","open","net","swap","gap","double","R-mild","R-large","C-mild","C-large"):
        work=parse_pair(inputs)
        parts,elements,nets,wanted,actual,pins=connectivity(work)
        def pick(items):
            return min(items,key=lambda v:digest(pack([index,kind,v])))
        refs=sorted({r for r,pad in wanted})
        def values(k):
            return [r for r in refs if re.fullmatch(k+"[0-9]+",r) and
                    quantity(parts[r].get("value")) and parts[r].get("value")==elements[r].get("value")]
        sites=[]
        omit=None
        if kind in ("value","double","missing"):
            omit=pick(values("R"))
            e=elements[omit]
            if kind=="missing":
                work["brd"].find(".//elements").remove(e)
                sites.append("missing:"+omit)
            else:
                e.set("value","330")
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
        if "-" in kind:
            if not values(kind[0]):
                continue
            r=pick(values(kind[0]))
            val=quantity(parts[r].get("value"))*{"R-mild":1.6,"R-large":100,"C-mild":.3,"C-large":.001}[kind]
            label=f"{val:.9g}" if r[0]=="R" else f"{val*1e9:.9g}nF"
            for obj in (parts,elements):
                obj[r].set("value",label)
            sites.append("electrical:"+r)
        altered=serial(work)
        check(sites and fingerprint(inputs)!=fingerprint(altered),"ineffective intervention")
        yield kind,altered,sites


def manifest(p):
    return {x.relative_to(p).as_posix():digest(x.read_bytes()) for x in sorted(p.rglob("*")) if x.is_file()}


def prepare(p):
    folder=p/"input"
    folder.mkdir()
    keys={}
    seen=set()
    for name,b,y in generate():
        save(folder/(name+".json"),b)
        keys[name]=y
        # Repeated IDs do not define novelty.
        sig=digest(pack(sorted([pack(x).decode() for x in b.values()])))
        check(sig not in seen,"duplicate switch bank")
        seen.add(sig)
    for i in range(len(read(HERE/"boards.json"))):
        for kind,raw,sites in variants(source(p/"sources",i),i):
            name="e"+str(len(keys))
            keys[name]=dict(project=i,kind=kind,sites=sites)
            (folder/name).mkdir()
            for ext,data in raw.items():
                (folder/name/("project."+ext)).write_bytes(data)
            check(fingerprint(raw) not in seen,"duplicate pair")
            seen.add(fingerprint(raw))
    save(p/"labels.json",keys)
    return dict(code=code(),inputs=digest(pack(manifest(folder))),labels=digest(pack(keys)),
                banks=60,real=len(keys)-60,sites=sum(len(y["sites"]) for y in keys.values()),
                syntheticMetric="Exact site set changed, correct alarm set and electrical recovery. "
                    "Also report exact original parameters. Clean samples excluded from recovery.")


def run(p):
    lock=read(HERE/"freeze.json")
    check(lock["code"]==code() and lock["inputs"]==digest(pack(manifest(p/"input"))),"input drift")
    out=p/"measured"
    out.mkdir()
    save(out/"runtime.json",dict(simulator=version()))
    for f in sorted((p/"input").iterdir()):
        dest=out/f.stem
        if f.is_dir():
            repair(read_pair(f),dest)
        else:
            dest.mkdir()
            report,after=solve_switch(read(f))
            save(dest/"review.json",report)
            save(dest/"after.json",after)
            # Record a cold independent re-run of the persisted output.
            from simulator import simulate
            simulate.cache_clear()
            save(dest/"post.json",{k:readout(x) for k,x in read(dest/"after.json").items()})
        print(f.stem,flush=True)
    check(lock["inputs"]==digest(pack(manifest(p/"input"))) and code()==lock["code"],"changed input")
    save(p/"seal.json",dict(freeze=digest(pack(lock)),output=digest(pack(manifest(out)))))


def totals(rows):
    keys="positive correct detected sites hits strict edited exact".split()
    return dict(n=len(rows),**{k:sum(r[k] for r in rows) for k in keys},
                falseAlarm=sum(not r["positive"] and not r["correct"] for r in rows),
                cleanEdited=sum(not r["positive"] and r["edited"] for r in rows))


def score(p):
    lock=read(HERE/"freeze.json")
    keys=read(p/"labels.json")
    out=p/"measured"
    check(code()==lock["code"] and lock["inputs"]==digest(pack(manifest(p/"input"))) and
          digest(pack(keys))==lock["labels"] and read(p/"seal.json")==dict(freeze=digest(pack(lock)),
          output=digest(pack(manifest(out)))),"seal")
    rows=[]
    inventory=[]
    for k,y in keys.items():
        dest=out/k
        report=read(dest/"review.json")
        if k.startswith("s"):
            raw=read(p/"input"/(k+".json"))
            after=read(dest/"after.json")
            check((report,after)==solve_switch(raw),"switch replay")
            check(read(dest/"post.json")=={n:readout(x) for n,x in after.items()},"persisted switch")
            r=grade_switch(raw,after,report,y)
            r.update(stages=len(raw),truth=sorted(y["sites"]),project=None)
        else:
            raw=read_pair(p/"input"/k)
            final=read_pair(dest)
            before=examine(parse_pair(raw))
            check(pack(before)==pack(report),"review replay")
            gold=source(p/"sources",y["project"])
            truth=set(y["sites"])
            found=set(report["findings"])
            post=examine(parse_pair(final))
            changed=raw!=final
            exact=fingerprint(gold)==fingerprint(final)
            strict=bool(truth) and found==truth and changed and exact and not post["findings"]
            r=dict(positive=bool(truth),correct=bool(truth)==bool(found),detected=bool(truth&found),
                sites=len(truth),hits=len(truth&found),strict=strict,edited=changed,
                alarms=sorted(found),truth=sorted(truth),project=y["project"],kind=y["kind"],
                exact=exact and bool(truth),extra=len(found-truth))
            if not truth:
                inventory.append(dict(project=y["project"],connected=report["connected"],pads=report["pads"],
                   rc=len(report["rc"]),rc_tested=len(set(report["rc"])&report["probes"].keys()),
                   tested=len(report["probes"]),tests=dict(Counter(x["test"] for x in report["probes"].values()))))
        rows.append(dict(case=k,**r))
    real=[r for r in rows if r["project"] is not None]
    banks=[r for r in rows if r["project"] is None]
    def groups(a):
        return {g:totals([r for r in a if r["kind"]==g]) for g in sorted({r["kind"] for r in a})}
    return dict(runtime=read(out/"runtime.json"),seal=read(p/"seal.json"),inventory=inventory,
        real=totals(real),synthetic=totals(banks),stages=sum(r["stages"] for r in banks),
        byReal=groups(real),byBank=groups(banks),
        shared=totals([r for r in real if "-" in r["kind"]]),
        layout=totals([r for r in real if "-" not in r["kind"]]),
        projects=[totals([r for r in real if r["project"]==i]) for i in range(len(inventory))]),rows


if __name__=="__main__":
    action,p=sys.argv[1],Path(sys.argv[2])
    if action=="freeze":
        save(HERE/"freeze.json",prepare(p))
    elif action=="prepare":
        check(prepare(p)==read(HERE/"freeze.json"),"wrong trial")
    elif action=="run":
        run(p)
    elif action=="score":
        summary,rows=score(p)
        save(p/"summary.json",summary)
        save(p/"rows.json",rows)
        print(summary["real"],summary["synthetic"])
