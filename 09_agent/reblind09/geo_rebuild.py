"""Recover passive slots independently of any clean file, BOM, or case ID."""
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path
import re
import math
import sys
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent/"field09")]
from field_facts import anchors, analyze, clean, read, quantity
from slots import alternatives, templates, place
from residual import pose, point, xy


def nominal(kind, ds):
    # Never treat a footprint dimension as a nominal value.
    rx = (r"(\d+(?:\.\d+)?[kKM]?)(?:OHM|ohm)" if kind=="R" else
          r"(\d+(?:\.\d+)?[pPnuNUµμ][Ff])")
    m = re.match(rx,ds)
    if not m:
        return None
    v = m[1]
    return v if kind=="R" else v[:-1].lower()+"F"


def ref_for(kind, names):
    seq = sorted(int(r[1:]) for r in names if re.fullmatch(kind+"[1-9][0-9]{0,3}",r))
    if seq:
        gaps = set(range(1,max(seq)+1))-set(seq)
        if len(gaps)==1:
            return kind+str(min(gaps)),"interior"
        if not gaps:
            return kind+str(max(seq)+1),"tail"
        inner = [i for i in gaps if i-1 in seq and i+1 in seq]
        if len(inner)==1:
            return kind+str(inner[0]),"neighbours"
    return next(kind+str(i) for i in range(90001,100000) if kind+str(i) not in names),"temporary"


def ends(doc):
    sch,_,packages,_ = anchors.terminals(doc)
    # A labelled dangling segment is often a deliberate net stub.
    loose = {}
    for pos,items in sch.items():
        if len(items)!=1:
            continue
        name,seg = items[0]
        loose[pos] = (name,seg)
    blocked = set()
    for e in doc["brd"].findall(".//elements/element"):
        for pkg in packages[e.get("library"),e.get("package")]:
            for pad in pkg.findall("smd")+pkg.findall("pad"):
                blocked.add(pose(xy(pad),e,xy(e)))
    copper = defaultdict(Counter)
    for signal in doc["brd"].findall(".//signals/signal"):
        blocked.update(point(*xy(v)) for v in signal.findall("via"))
        for w in signal.findall("wire"):
            if w.get("layer") in ("1","16"):
                for side in "12":
                    pos=point(float(w.get("x"+side)),float(w.get("y"+side)))
                    copper[w.get("layer"),pos][signal.get("name")] += 1
    layers = {layer:{pos:next(iter(v.items())) for (l,pos),v in copper.items()
                     if l==layer and pos not in blocked and len(v)==1} for layer in ("1","16")}
    return loose,layers,packages


def enumerate_slots(doc):
    if len(doc["sch"].findall(".//sheets/sheet"))!=1:
        return [],[]
    sch,layers,packages = ends(doc)
    parts,elements,_,_,_,_ = anchors.connectivity(doc)
    names = set(parts)|set(elements)
    strong,weak = {},{}
    convention = Counter((r[0],i.get("rot","R0")) for i in doc["sch"].findall(".//instance")
                         if (r:=i.get("part","")))
    for kind,p,sym,e,links in templates(doc,packages):
        if len(links)!=2:
            continue
        pos = [x[2] for x in links]
        left = list(alternatives(sch,pos))
        if not left:
            continue
        ref,basis = ref_for(kind,names)
        pkg = e.get("package")
        for center,rot,a,b in left:
            if a[0]==b[0] or any(math.dist(xy(i),center)<.15 for i in doc["sch"].findall(".//instance")):
                continue
            nets = (a[0],b[0])
            terminal = any(g.find("pinref") is None or g.find("label") is None for _,g in (a,b))
            # Conventional bound nets may both terminate on other pins.
            if not terminal and len(sch)>4:
                continue
            key = (kind,tuple(sorted(nets)),tuple(sorted(pose(x,{"rot":rot},center) for x in pos)))
            # A reflected symbol can have identical physical terminals. Follow the
            # nearest existing same-family symbol only if every endpoint stays fixed.
            target = [pose(q,{"rot":rot},center) for q in pos]
            rotations = {m+"R"+str(a) for m in ("","M") for a in (0,90,180,270)
                         if [pose(q,{"rot":m+"R"+str(a)},center) for q in pos]==target}
            styles = [(math.dist(xy(i),center),i.get("rot","R0")) for i in doc["sch"].findall(".//instance")
                      if i.get("part","").startswith(kind) and i.get("rot","R0") in rotations]
            if styles:
                rot = min(styles)[1]
            info = dict(kind=kind,ref=ref,basis=basis,nets=nets,pkg=pkg,part=p,inst=sym,element=e,
                center=center,rot=rot,links=[(k,pad,n,seg) for (k,pad,*_),(n,seg) in zip(links,(a,b))])
            if (terminal and len(sch)<=4) or (a[1].find("label") is None and b[1].find("label") is None):
                weak.setdefault(key,info)
            for layer,pads in layers.items():
                offsets = [((-x[3][0],x[3][1]) if layer=="16" else x[3]) for x in links]
                for t,tr,c,d in alternatives(pads,offsets):
                    if (c[0],d[0])!=nets or (min(c[1],d[1])>1 and len(sch)>2):
                        continue
                    if any(math.dist(xy(u),t)<.3 for u in elements.values()):
                        continue
                    if layer=="16":
                        tr="MR"+str((-int(tr[1:]))%360)
                    if any(pads.get(pose(q[3],{"rot":tr},t),(None,))[0]!=n for q,n in zip(links,nets)):
                        continue
                    ds = p.get("deviceset")
                    model = (p.get("library"),ds,p.get("device"))
                    addr = (key,layer,t,model)
                    value = nominal(kind,ds)
                    score = (int(terminal),int(c[1]==1)+int(d[1]==1),
                             int(kind=="C" and rot in ("R0","R90","MR0","MR90")),convention[kind,rot])
                    if addr not in strong or score>strong[addr]["score"]:
                        strong[addr] = dict(info,t=t,tr=tr,model=model,fixed=value,score=score)
    return list(strong.values()), list(weak.values())


def signature(nets):
    def family(n):
        n=n.upper()
        if n in {"GND","AGND","DGND","PGND","0V"}:
            return "ground"
        if re.fullmatch(r"\+?(?:VCC|VDD|VIN|VBUS|VUSB|RAW|\d+(?:\.\d+)?V\d*)",n):
            return "rail"
        if re.search("SDA|SCL",n):
            return "bus"
        if re.search("XTAL|OSC|^X[12]$",n):
            return "clock"
        return "signal"
    return sorted(map(family,nets))


def analogues(x,parts):
    return {r:p for r,p in parts.items() if p["kind"]==x["kind"] and p["pkg"]==x["pkg"]
            and signature([a for a,b in p["pads"].values()])==signature(x["nets"]) and
            quantity(p["sch"],x["kind"]) and p["sch"]==p["pcb"]}


def choose(raw,parts):
    strong,weak = enumerate_slots(raw)
    out = dict(strong=len(strong),weak=len(weak),ref=None,reason="none",evidence=None)
    options = strong or weak
    if not options:
        return out,None
    refs = {x["ref"] for x in options}
    if len(refs)==1:
        out["ref"] = next(iter(refs))
    out["reason"]="unresolved span"
    if not strong:
        if len(weak)>4:
            out["ref"]=None
        return out,None
    rank = max(x["score"][:2] for x in strong)
    best = [x for x in strong if x["score"][:2]==rank]
    sites = {(x["kind"],x["t"],tuple(sorted(x["nets"])),tuple(sorted((k,n) for k,_,n,_ in x["links"]))) for x in best}
    if len({s[:3] for s in sites})!=1:
        return out,None
    ps = raw["sch"].findall(".//parts/part")
    used = Counter((p.get("library"),p.get("deviceset"),p.get("device")) for p in ps)
    unseen = {o["model"] for o in best if not used[o["model"]] and o["fixed"]}
    if len(unseen)==1:
        best = [x for x in best if x["model"] in unseen]
    elif len({o["model"] for o in best})>1:
        # Select a common part only for two demonstrably symmetric neighbours.
        def peers(o):
            names = {p.get("name") for p in ps if (p.get("library"),p.get("deviceset"),
                                                    p.get("device"))==o["model"]}
            i = int(o["ref"][1:])
            return all(o["kind"]+str(j) in names for j in (i-1,i+1))
        near = analogues(best[0],parts)
        families = {v["library"] for v in near.values()}
        contextual = [o for o in best if o["model"][1] in families]
        nearby = contextual if len(families)==1 and contextual else [x for x in best if peers(x)]
        if nearby:
            best = nearby
        else:
            models = {o["model"] for o in best}
            counts = sorted(((used[m],m) for m in models),reverse=True)
            if counts[0][0]>=2 and counts[0][0]>sum(z[0] for z in counts[1:]) and near:
                best = [x for x in best if x["model"]==counts[0][1]]
    if len({o["model"] for o in best})!=1:
        return out,None
    top = max(x["score"] for x in best)
    best = [x for x in best if x["score"]==top]
    if len({x["center"] for x in best})!=1:
        return out,None
    x = best[0]
    kind = x["kind"]
    q = x["fixed"]
    source = "fixed"
    if not q:
        peers = {r:p for r,p in parts.items() if p["kind"]==kind and p["pkg"]==x["pkg"]
                 and p["library"]==x["part"].get("deviceset") and p["sch"]==p["pcb"]}
        same = [v["sch"] for v in peers.values() if {a for a,b in v["pads"].values()}==set(x["nets"])]
        seq = [kind+str(int(x["ref"][1:])+d) for d in (-1,1)]
        adj = [peers[i]["sch"] for i in seq if i in peers]
        values = same if len(same)>=2 else adj if len(adj)==2 else [v["sch"] for v in peers.values()]
        relatives=[v["sch"] for v in analogues(x,parts).values() if v["library"]==x["model"][1]]
        if len(relatives)>=2 and len({quantity(v,kind) for v in relatives})==1:
            values=relatives
        if len(values)>=2 and len({quantity(v,kind) for v in values})==1:
            q = values[0]
            source = "peer"
    if not q or not quantity(q,kind):
        out["reason"]="insufficient value evidence"
        return out,None
    out.update(ref=x["ref"],evidence=source,reason="candidate",basis=x["basis"])
    return out,dict(x,value=q)


def insert(doc,slot):
    p,s,e = [deepcopy(slot[k]) for k in ("part","inst","element")]
    ref = slot["ref"]
    for node in (p,e):
        node.attrib.update(name=ref,value=slot["value"])
    s.set("part",ref)
    place(s,slot["center"],slot["rot"])
    place(e,slot["t"],slot["tr"])
    # Preserve explicit library URNs only if the embedded package and device agree.
    for ext,node in (("sch",p),("brd",e)):
        libs=[x for x in doc[ext].findall(".//libraries/library") if x.get("name")==node.get("library")]
        if len(libs)==1 and libs[0].get("urn"):
            node.set("library_urn",libs[0].get("urn"))
    doc["sch"].find(".//parts").append(p)
    doc["sch"].find(".//instances").append(s)
    doc["brd"].find(".//elements").append(e)
    nets = {n.get("name"):n for n in doc["brd"].findall(".//signals/signal")}
    for k,pad,net,seg in slot["links"]:
        seg.insert(0,ET.Element("pinref",part=ref,gate=s.get("gate"),pin=k))
        n = nets[net]
        n.insert(len(n.findall("contactref")),ET.Element("contactref",element=ref,pad=pad))
    return p,s,e
