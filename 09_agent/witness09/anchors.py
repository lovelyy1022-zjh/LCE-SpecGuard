"""Direct pin contacts and generic two-terminal reconstruction. No reference files."""
from collections import defaultdict, Counter
from copy import deepcopy
from pathlib import Path
import math
import sys
import re

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"net09"))
from reason import electrical_data, parse_pair, features, library, connectivity, number, rail
from residual import geometry, xy, pose, point
from slots import vacant, templates, alternatives, place
from modules import role, compare, led_current
from power import transient


def pin_positions(doc):
    """Instance, gate and pin must agree. A supply symbol alone may terminate a segment."""
    parts = {p.get("name"):p for p in doc["sch"].findall(".//parts/part")}
    libs = {lib.get("name"):lib for lib in doc["sch"].findall(".//schematic/libraries/library")}
    result = defaultdict(list)
    for inst in doc["sch"].findall(".//instances/instance"):
        r, gate = inst.get("part"),inst.get("gate")
        p = parts[r]
        lib = libs[p.get("library")]
        ds = [d for d in lib.findall("./devicesets/deviceset") if d.get("name")==p.get("deviceset")]
        if len(ds)!=1:
            continue
        symbols = {g.get("symbol") for g in ds[0].findall("./gates/gate") if g.get("name")==gate}
        for s in lib.findall("./symbols/symbol"):
            if s.get("name") not in symbols:
                continue
            for pin in s.findall("pin"):
                result[r,gate,pin.get("name")].append(pose(xy(pin),inst,xy(inst)))
    return {k:v[0] for k,v in result.items() if len(v)==1}


def identity(pin):
    return tuple(pin.get(k) for k in ("part","gate","pin"))


def terminals(doc):
    sch,copper,packages=vacant(doc)
    coords=pin_positions(doc)
    direct=set()
    for net in doc["sch"].findall(".//nets/net"):
        for seg in net.findall("segment"):
            refs=seg.findall("pinref")
            if len(refs)!=1 or seg.find("wire") is not None or seg.find("label") is not None:
                continue
            pos=coords.get(identity(refs[0]))
            if pos is not None:
                sch[pos].append((net.get("name"),seg))
                direct.add(pos)
    return sch,copper,packages,direct


def candidates(doc):
    if len(doc["sch"].findall(".//sheets/sheet"))!=1:
        return {}
    sch,copper,packages,direct=terminals(doc)
    if min(len(sch),len(copper))<2:
        return {}
    parts,elements,*_=connectivity(doc)
    sites={}
    for kind,part,sym,foot,links in templates(doc,packages):
        # Generic evidence only. Do not reinterpret a coded device as a generic passive.
        name=part.get("deviceset","")
        if library(dict(kind=kind,device=name)) or re.search(r"\d+(?:\.\d+)?[KkMm]?(?:OHM|[pnuµ]F)",name,re.I):
            continue
        left=list(alternatives(sch,[l[2] for l in links]))
        if not left:
            continue
        for t,tr,c,d in alternatives(copper,[l[3] for l in links]):
            if len(c)!=1 or len(d)!=1 or c==d:
                continue
            if any(math.dist(xy(e),t)<.35 for e in elements.values()):
                continue
            for s,sr,a,b in left:
                if len(a)!=1 or len(b)!=1 or a[0][0] not in c or b[0][0] not in d:
                    continue
                if any(math.dist(xy(u),s)<.2 for u in doc["sch"].findall(".//instances/instance")):
                    continue
                if not any(seg.find("label") is None or seg.find("pinref") is None for _,seg in (a[0],b[0])):
                    continue
                # Unpolarized capacitors may have an asymmetric drawing origin.
                # Follow the drafting convention of slots.locate.
                if kind=="C" and "GND" in c|d and sr in ("R180","R270"):
                    continue
                nets=tuple(sorted(c|d))
                key=(kind,s,t,nets,part.get("library"),name,part.get("device"),foot.get("package"))
                anchors=[(k,pad,n,seg) for (k,pad,*_),(n,seg) in zip(links,(a[0],b[0]))]
                count=sum(pose(x[2],{"rot":sr},s) in direct for x in links)
                sites.setdefault(key,(part,sym,foot,sr,tr,anchors,count))
    return sites


def choose(kind,nets,info,pkg):
    """Hypotheses, not a claim of a unique BOM. Require a counterfactual response."""
    family=role(kind,nets,info)
    supply=next((rail(n) for n in nets if rail(n)),None)
    values=[x["value"] for x in info.values() if x["kind"]==kind and x["pkg"]==pkg
            and not library(x) and len(x["nodes"])==2]
    votes=Counter(number(v) for v in values)
    leader=votes.most_common(1)
    peer=leader[0][0] if len(votes)==1 or (leader and leader[0][1]*2>len(values)) else None
    result=dict(role=family,peer=peer,assumed=True)
    if kind=="R" and family in ("indicator","pull-up","bus pull","pull-down"):
        if family=="indicator":
            # LED in series with a single isolated signal. Resistive bias near a
            # shared LED branch must not be mistaken for a series LED resistor.
            other=[n for n in nets if rail(n) is None]
            if len(other)!=1 or sum(other[0] in x["nodes"] for x in info.values())!=1:
                return None,result
            v=supply or 3.3
            if not 1.2<=v<=6:
                return None,result
            trials={str(r):led_current(v,r) for r in (330,1000,2200,4700,10000,22000)}
            result.update(unit="mA",trials=trials,open=led_current(v,1e10))
            viable=[int(r) for r,a in trials.items() if .075<=a<=5 and a>result["open"]]
            if not viable:
                return None,result
            pick=peer if peer in viable else min(viable,key=lambda r:abs(trials[str(r)]-.16))
            return f"{pick:g}",result
        trial=compare(kind,nets,info,[])
        result["probe"]=trial
        good={x["value"] for x in trial["trials"] if x["passed"]}
        for v in (peer,4700 if family=="bus pull" else 10000,4700,2200):
            if v in good and 1000<=v<=47000:
                return f"{v:g}",result
    if kind=="C" and "GND" in nets and (supply or set(nets)&{"V+","VUSB","VBUS"}):
        # Test this local high-frequency branch on its own. Parallel bulk on a
        # remote branch cannot substitute for its local current step.
        absent=transient((),20,100)
        probes={k:transient((number(k),),20,100) for k in ("10nF","100nF","1uF","10uF")}
        result.update(unit="mV",trials=probes,open=absent)
        good=[k for k,x in probes.items() if x<absent and x<=50]
        for label in good:
            if math.isclose(number(label),peer or 0):
                return label,result
        if "100nF" in good:
            return "100nF",result
    return None,result


def propose(doc,info):
    found=candidates(doc)
    summary=dict(possible=len(found))
    if len(found)!=1:
        return summary,None
    key,(part,sym,foot,sr,tr,anchors,count)=next(iter(found.items()))
    kind,s,t,nets,lib,ds,device,pkg=key
    value,probe=choose(kind,nets,info,pkg)
    summary.update(kind=kind,sch=s,brd=t,nets=nets,package=pkg,directPins=count,probe=probe,value=value)
    if not value:
        return summary,None
    parts,elements,*_=connectivity(doc)
    ref=next((kind+str(i) for i in range(90001,100000)
              if kind+str(i) not in parts and kind+str(i) not in elements),None)
    if not ref:
        return summary,None
    part,sym,foot=map(deepcopy,(part,sym,foot))
    for node in (part,foot):
        node.set("name",ref)
        node.set("value",value)
    sym.set("part",ref)
    place(sym,s,sr)
    place(foot,t,tr)
    return summary,(ref,(part,sym,foot,anchors))


def recheck(saved,ref):
    """Resolve physical and logical contacts afresh from the persisted files."""
    doc=electrical_data(parse_pair(saved))
    a,b,nets,wanted,actual,_=connectivity(doc)
    inst=[s for s in doc["sch"].findall(".//instances/instance") if s.get("part")==ref]
    if ref not in a or ref not in b or len(inst)!=1:
        return False
    sym=inst[0]
    links=geometry(doc,a[ref],sym,b[ref])
    if len(links)!=2:
        return False
    positions=pin_positions(doc)
    for k,pad,ds,dt in links:
        n=wanted.get((ref,pad))
        if n not in nets or [net for net,_ in actual[ref,pad]]!=[n]:
            return False
        t=pose(dt,b[ref],xy(b[ref]))
        if not any(point(float(w.get("x"+i)),float(w.get("y"+i)))==t
                   for w in nets[n].findall("wire") if w.get("layer")=="1" for i in "12"):
            return False
        segs=[s for net in doc["sch"].findall(".//nets/net") if net.get("name")==n
              for s in net.findall("segment") if any(identity(p)==(ref,sym.get("gate"),k)
                                                      for p in s.findall("pinref"))]
        if len(segs)!=1:
            return False
        pos=pose(ds,sym,xy(sym))
        seg=segs[0]
        if any(point(float(w.get("x"+i)),float(w.get("y"+i)))==pos
               for w in seg.findall("wire") for i in "12"):
            continue
        if not any(p.get("part")!=ref and positions.get(identity(p))==pos for p in seg.findall("pinref")):
            return False
    return True
