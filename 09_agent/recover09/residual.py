"""Reconstruct interior holes in regular two-pin channels using independent CAD anchors."""
from collections import defaultdict,Counter
from copy import deepcopy
from decimal import Decimal
from itertools import product
import math
import re
import xml.etree.ElementTree as ET

def xy(obj):
    return float(obj.get("x")),float(obj.get("y"))


def point(x,y):
    return round(x,4),round(y,4)


def pose(offset,instance,center):
    rot=instance.get("rot","R0")
    m=re.fullmatch(r"S?(M?)R(-?[\d.]+)",rot)
    if not m:
        raise ValueError("rotation")
    angle=math.radians(float(m[2]))
    x,y=offset
    c,s=math.cos(angle),math.sin(angle)
    return point(center[0]+(-1 if m[1] else 1)*(x*c-y*s),center[1]+x*s+y*c)


def move(node,center,ref):
    node=deepcopy(node)
    node.set("part" if node.tag=="instance" else "name",ref)
    for k,v in zip("xy",center):
        shift=Decimal(str(v))-Decimal(node.get(k))
        for item in [node,*node.findall("attribute")]:
            if item.get(k) is not None:
                item.set(k,format((Decimal(item.get(k))+shift).normalize(),"f"))
    return node


def endpoints(doc):
    # Keep segment identity. A pin must be assigned to its own segment, not just a net name.
    sch=defaultdict(list)
    copper=defaultdict(set)
    for net in doc["sch"].findall(".//nets/net"):
        for seg in net.findall("segment"):
            count=Counter(point(float(w.get("x"+i)),float(w.get("y"+i)))
                          for w in seg.findall("wire") for i in "12")
            for pos,n in count.items():
                if n==1:
                    sch[pos].append((net.get("name"),seg))
    for sig in doc["brd"].findall(".//signals/signal"):
        for w in sig.findall("wire"):
            if w.get("layer")=="1":
                for i in "12":
                    copper[point(float(w.get("x"+i)),float(w.get("y"+i)))].add(sig.get("name"))
    return sch,copper


def geometry(doc,part,inst,elem):
    libs=[l for l in doc["sch"].findall(".//schematic/libraries/library") if l.get("name")==part.get("library")]
    packages=[p for l in doc["brd"].findall(".//board/libraries/library") if l.get("name")==elem.get("library")
              for p in l.findall("./packages/package") if p.get("name")==elem.get("package")]
    if len(libs)!=1 or len(packages)!=1 or "M" in elem.get("rot",""):
        return []
    lib=libs[0]
    ds=next(d for d in lib.findall("./devicesets/deviceset") if d.get("name")==part.get("deviceset"))
    gate=next(g for g in ds.findall("./gates/gate") if g.get("name")==inst.get("gate"))
    symbol=next(s for s in lib.findall("./symbols/symbol") if s.get("name")==gate.get("symbol"))
    device=next(d for d in ds.findall("./devices/device") if d.get("name")==part.get("device"))
    pads={s.get("name"):xy(s) for s in packages[0].findall("smd") if s.get("layer")=="1"}
    pins={s.get("name"):xy(s) for s in symbol.findall("pin")}
    links=[(c.get("pin"),c.get("pad")) for c in device.findall("./connects/connect")]
    if len(pads)!=2 or len(pins)!=2 or set(links)!={(k,v) for k,v in links if k in pins and v in pads}:
        return []
    return [(k,v,pins[k],pads[v]) for k,v in links]


def centers(series,i):
    # Use interpolation, plus the two one-sided pitches for rows broken into groups.
    out=set()
    for j,k in ((i-1,i+1),(i-2,i-1),(i+1,i+2)):
        if j in series and k in series:
            a,b=xy(series[j]),xy(series[k])
            out.add(point(*(x+(y-x)*(i-j)/(k-j) for x,y in zip(a,b))))
    return out


def holes(doc):
    parts={n.get("name"):n for n in doc["sch"].findall(".//parts/part")}
    elements={n.get("name"):n for n in doc["brd"].findall(".//elements/element")}
    instances={n.get("part"):n for n in doc["sch"].findall(".//instances/instance")}
    if len(doc["sch"].findall(".//sheets/sheet"))!=1:
        return {}
    sch,copper=endpoints(doc)
    results={}
    for kind in ("R","C"):
        idx={int(r[1:]):r for r in parts.keys()&elements.keys()&instances.keys()
             if re.fullmatch(kind+"[1-9][0-9]{0,4}",r)}
        for i in sorted({j+1 for j in idx if j+2 in idx and j+1 not in idx}):
            target=kind+str(i)
            if target in parts or target in elements or target in instances:
                continue
            def signature(r):
                return (parts[r].get("library"),parts[r].get("deviceset"),parts[r].get("device"),
                        parts[r].get("value"),elements[r].get("package"),instances[r].get("rot"),elements[r].get("rot"))
            donor=idx[i-1]
            sig=signature(donor)
            peers={j:r for j,r in idx.items() if signature(r)==sig and elements[r].get("value")==sig[3]}
            if not sig[3] or len(peers)<3 or i+1 not in peers or i-1 not in peers:
                continue
            sym,foot=instances[donor],elements[donor]
            links=geometry(doc,parts[donor],sym,foot)
            if len(links)!=2:
                continue
            options=[]
            for s,t in product(centers({j:instances[r] for j,r in peers.items()},i),
                               centers({j:elements[r] for j,r in peers.items()},i)):
                if any(math.dist(xy(e),t)<.3 for e in elements.values()) or any(
                    math.dist(xy(e),s)<.3 for e in instances.values()):
                    continue
                anchors=[]
                for k,v,ds,dt in links:
                    pos=pose(dt,foot,t)
                    nets=copper.get(pos,set())
                    matches=[(net,seg) for net,seg in sch.get(pose(ds,sym,s),[]) if net in nets]
                    if len(nets)!=1 or len(matches)!=1:
                        break
                    anchors.append((k,v,*matches[0]))
                if len(anchors)==2 and anchors[0][2]!=anchors[1][2]:
                    options.append((s,t,anchors))
            if len(options)!=1:
                continue
            s,t,anchors=options[0]
            part=deepcopy(parts[donor])
            part.set("name",target)
            results[target]=(part,move(sym,s,target),move(foot,t,target),anchors)
    return results


def insert(doc,candidates):
    signals={x.get("name"):x for x in doc["brd"].findall(".//signals/signal")}
    for ref,(part,sym,foot,links) in candidates.items():
        doc["sch"].find(".//parts").append(part)
        doc["sch"].find(".//instances").append(sym)
        doc["brd"].find(".//elements").append(foot)
        for pin,pad,net,seg in links:
            seg.insert(0,ET.Element("pinref",part=ref,gate=sym.get("gate"),pin=pin))
            signals[net].insert(0,ET.Element("contactref",element=ref,pad=pad))
