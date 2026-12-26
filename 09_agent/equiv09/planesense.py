"""Top-side copper candidates from a trace endpoint and a return polygon.
An EAGLE polygon outline is a hypothesis, not a verified filled connection.
"""
import math
from collections import Counter

from slots import alternatives, vacant, templates, quantity
from modules import rail
from recover import connectivity, library
from residual import pose, xy, point


def distance(p, a, b):
    v = (b[0]-a[0], b[1]-a[1])
    q = (p[0]-a[0], p[1]-a[1])
    t = max(0, min(1, sum(i*j for i,j in zip(v,q))/(sum(i*i for i in v) or 1)))
    return math.hypot(q[0]-t*v[0], q[1]-t*v[1])


def inside(p, poly, margin):
    vertices = poly.findall("vertex")
    if len(vertices)<3 or any(v.get("curve","0") != "0" for v in vertices):
        return False
    pts = list(map(xy, vertices))
    odd = False
    for a,b in zip(pts, pts[1:]+pts[:1]):
        if distance(p,a,b) <= margin:
            return False
        if (a[1]>p[1]) != (b[1]>p[1]):
            if p[0] < a[0] + (b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1]):
                odd = not odd
    return odd


def solid(doc, ground, pos, radius):
    nets = doc["brd"].findall(".//signals/signal")
    found = False
    for n in nets:
        for poly in n.findall("polygon"):
            if poly.get("layer") != "1":
                continue
            if any(v.get("curve","0") != "0" for v in poly.findall("vertex")):
                return False
            if n.get("name") == ground and poly.get("pour","solid") == "solid":
                found |= inside(pos,poly,radius)
            else:
                pts = [xy(v) for v in poly.findall("vertex")]
                if inside(pos,poly,0) or any(distance(pos,a,b) <= radius for a,b in zip(pts,pts[1:]+pts[:1])):
                    return False
        if n.get("name") != ground:
            for w in n.findall("wire"):
                if w.get("layer") != "1":
                    continue
                a,b = points(w)
                if distance(pos,a,b) <= radius + float(w.get("width","0"))/2:
                    return False
    return found


def points(w):
    return tuple(point(float(w.get("x"+i)),float(w.get("y"+i))) for i in "12")


def hypotheses(doc, info, slot):
    # Enumerate all four orientations. Never force a choice based on ref sequence.
    if slot.get("brd") is not None or slot["kind"] != "C" or "GND" not in slot["nets"]:
        return []
    supply = next((s for s in slot["nets"] if rail(s)), None)
    if not supply:
        return []
    sch,copper,packages = vacant(doc)
    parts,elements,nets,*_ = connectivity(doc)
    degree = Counter(pos for w in nets[supply].findall("wire") if w.get("layer")=="1"
                     for pos in points(w))
    pads = []
    for e in elements.values():
        for pkg in packages[e.get("library"),e.get("package")]:
            for pad in pkg.findall("smd")+pkg.findall("pad"):
                pads.append((pose(xy(pad),e,xy(e)),max(float(pad.get(k,"0")) for k in ("dx","dy","diameter"))/2))
    used = {(p.get("library"),p.get("deviceset")) for p in parts.values()}
    options = {}
    for kind,part,sym,foot,links in templates(doc,packages):
        if kind != "C":
            continue
        ds = part.get("deviceset")
        val = library(dict(kind=kind,device=ds))
        key = (part.get("library"),foot.get("package"))
        pkg, = packages[key]
        radius = .15+max(math.hypot(float(p.get("dx")),float(p.get("dy")))/2 for p in pkg.findall("smd"))
        for s,sr,a,b in alternatives(sch,[x[2] for x in links]):
            if s != slot["sch"] or len(a)!=1 or len(b)!=1 or {a[0][0],b[0][0]} != {supply,"GND"}:
                continue
            i = int(a[0][0] != supply)
            for pos,ns in copper.items():
                if ns != {supply} or degree[pos]!=1:
                    continue
                for tr in ("R0","R90","R180","R270"):
                    offset = pose(links[i][3],{"rot":tr},(0,0))
                    t = point(pos[0]-offset[0],pos[1]-offset[1])
                    ret = pose(links[1-i][3],{"rot":tr},t)
                    if any(min(math.dist(pos,p),math.dist(ret,p)) <= r+radius for p,r in pads):
                        continue
                    if not solid(doc,"GND",ret,radius):
                        continue
                    if any(math.dist(xy(e),t)<.35 for e in elements.values()):
                        continue
                    options[t,ret,key,ds,part.get("device")] = dict(
                        center=t, groundPad=ret, package=key[1], device=ds,
                        value=val if quantity(val) else None, unused=(key[0],ds) not in used,
                        layer=1, fillUnverified=True)
    return list(options.values())
