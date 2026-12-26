"""Independent passive residuals and rating checks. Polygon hypotheses never grant writes."""
from collections import Counter, defaultdict
from fractions import Fraction
from math import dist, hypot, isfinite
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"arbiter09"))
import unseen
from unseen import remnant
from geo_rebuild import anchors, alternatives, point, pose, quantity, templates, xy


def ground(n):
    return n.upper() in {"0V","GND","AGND","DGND","VSS","PGND","VSSA","GNDA","GNDD"}


def _edge(p,a,b):
    v = b[0]-a[0], b[1]-a[1]
    s = max(0,min(1,((p[0]-a[0])*v[0]+(p[1]-a[1])*v[1])/(v[0]**2+v[1]**2 or 1)))
    return hypot(p[0]-a[0]-s*v[0], p[1]-a[1]-s*v[1])


def _polygon(p, shape, radius):
    """Return inside, outside, or None for a boundary, invalid or unsupported contour."""
    vertices = shape.findall("vertex")
    if len(vertices)<3 or any(float(v.get("curve",0)) for v in vertices):
        return None
    pts = [xy(v) for v in vertices]
    inside = False
    for a,b in zip(pts,pts[1:]+pts[:1]):
        if not all(map(isfinite,a)) or _edge(p,a,b)<=radius:
            return None
        if (a[1]>p[1]) != (b[1]>p[1]) and p[0]<a[0]+(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1]):
            inside = not inside
    return inside


def _return_window(doc, layer, name, p, radius, obstacles):
    """Require one solid outline, no cutout, pad, via or conflicting trace nearby."""
    if not ground(name) or any(dist(p,q)<=radius+r for q,r in obstacles):
        return False
    solid = 0
    for signal in doc["brd"].findall(".//signals/signal"):
        for via in signal.findall("via"):
            if dist(p,xy(via)) <= radius+max(float(via.get("diameter","0"))/2,
                                              float(via.get("drill","0"))/2+.15):
                return False
        for shape in signal.findall("polygon"):
            if shape.get("layer") != layer:
                continue
            inside = _polygon(p, shape, radius)
            if inside is None:
                return False
            if inside:
                if signal.get("name")!=name or shape.get("pour","solid")!="solid":
                    return False
                solid += 1
        if signal.get("name")!=name:
            for w in signal.findall("wire"):
                if w.get("layer")==layer and (float(w.get("curve",0)) or
                        _edge(p,*remnant._vertices(w))<=radius+float(w.get("width","0"))/2):
                    return False
    return solid==1


def _obstacles(doc, packages):
    for e in doc["brd"].findall(".//elements/element"):
        for pkg in packages[e.get("library"), e.get("package")]:
            for pad in pkg.findall("smd")+pkg.findall("pad"):
                r = max(hypot(float(pad.get("dx",0)),float(pad.get("dy",0)))/2,
                        float(pad.get("diameter",0))/2,float(pad.get("drill",0))/2)
                yield pose(xy(pad),e,xy(e)),r


def _returns(doc, seen):
    """Intersect a supply pin, an unoccupied routed leaf and an axial ground window."""
    packages,layers = remnant._routes(doc)
    targets = {sig.get("name") for sig in doc["brd"].findall(".//signals/signal")
               if ground(sig.get("name")) and sig.findall("polygon")}
    if not targets:
        return []
    tails = defaultdict(list)
    for sig in doc["brd"].findall(".//signals/signal"):
        n = sig.get("name")
        if ground(n):
            continue
        for wire in sig.findall("wire"):
            layer = wire.get("layer")
            if layer not in layers or float(wire.get("curve",0)):
                continue
            ends = remnant._vertices(wire)
            for a,b in (ends, ends[::-1]):
                if a!=b and layers[layer].get(a)==(n,1,a) and (a[0]==b[0] or a[1]==b[1]):
                    tails[n].append((layer,a,b))
    if not tails:
        return []
    names = {p.get("name") for p in doc["sch"].findall(".//parts/part")+
             doc["brd"].findall(".//elements/element")}
    obstacles = list(_obstacles(doc, packages))
    occupied = {tuple(v["nets"]) for v in seen}
    found = defaultdict(set)
    footprints = list(templates(doc,packages))
    for index,page in enumerate(unseen._sheets(doc)):
        left = remnant._terminals(page)
        if len(left)<2 or not any(x[0] in targets for x in left.values()):
            continue
        for kind,part,inst,elem,links in footprints:
            pkg = packages[elem.get("library"),elem.get("package")]
            if len(pkg)!=1:
                continue
            pads = {pad.get("name"):pad for pad in pkg[0].findall("smd")}
            for _,_,x,y in alternatives(left,[v[2] for v in links]):
                pair = tuple(sorted((x[0],y[0])))
                if pair in occupied:
                    continue
                m = int(x[0] not in targets)
                g,s = (x,y) if m==0 else (y,x)
                if g[0] not in targets or not tails.get(s[0]) or g[2] not in {"direct","wire","junction"}:
                    continue
                if s[2]=="stub" and g[2]!="direct" and s[1].find("pinref") is not None:
                    continue
                pad = pads[links[m][1]]
                radius = .12+hypot(float(pad.get("dx",0)),float(pad.get("dy",0)))/2
                for layer,a,b in tails[s[0]]:
                    for turn in (0,90,180,270):
                        tr = ("M" if layer=="16" else "")+"R"+str(turn)
                        dx,dy = pose(links[1-m][3], {"rot":tr}, (0,0))
                        center = point(a[0]-dx,a[1]-dy)
                        ret = pose(links[m][3], {"rot":tr},center)
                        if ((ret[0]-a[0])*(a[1]-b[1]) != (ret[1]-a[1])*(a[0]-b[0]) or
                            (ret[0]-a[0])*(a[0]-b[0])+(ret[1]-a[1])*(a[1]-b[1]) <= 0):
                            continue
                        if _return_window(doc,layer,g[0],ret,radius,obstacles):
                            key = index,tuple(sorted((x[3],y[3]))),pair
                            found[key].add((kind,layer,a,ret,center,elem.get("package")))
    rows = []
    for (_,_,pair), choices in sorted(found.items()):
        kinds = {z[0] for z in choices}
        if len(kinds)!=1:
            continue
        kind = next(iter(kinds))
        ref,basis = remnant._reference(kind,names)
        if basis in ("temporary","neighbours"):
            ref = ""
            # Report only a hypothesis when 1 is the sole single-site hole
            # and all other unused runs contain at least two consecutive numbers.
            ids = {int(v[1:]) for v in names if re.fullmatch(kind+r"[1-9]\d{0,3}",v)}
            if (len(choices)==1 and len(ids)>=3 and min(ids)==2 and
                    all(v+1 in ids or v+2 not in ids for v in ids)):
                ref,basis = kind+"1","isolated leading gap"
        hints = ["symbol and free route","axial ground outline","fill unverified"]
        if len(choices)==1:
            _,layer,a,ret,c,pkg = next(iter(choices))
            plan = dict(layer=layer,trace=a,ground=ret,center=c,package=pkg)
        else:
            plan = None
        rows.append(dict(ref=ref,basis=basis,alarm=bool(ref and plan),block=True,evidence=hints,
                         nets=list(pair),slot=None,groundHypothesis=plan))
    return rows


def _hints(x):
    # Pin-to-pin contact at one end and a detached label at the other leave
    # no independent drawing witness for a reflected 2-pin symbol.
    ends = [link[3] for link in x["links"]]
    direct = any(seg.find("wire") is None and len(seg.findall("pinref"))==1 for seg in ends)
    loose = any(seg.find("label") is not None and seg.find("pinref") is None for seg in ends)
    return dict(direct=direct, floatingLabel=loose)


def _first_discrete(doc,kind):
    """Do not treat a multi-gate resistor array as a single two-terminal peer."""
    names = {e.get("name") for e in doc["brd"].findall(".//elements/element")}
    names.update(p.get("name") for p in doc["sch"].findall(".//parts/part"))
    refs = {n for n in names if re.fullmatch(kind+r"\d+",n)}
    owners = Counter(i.get("part") for i in doc["sch"].findall(".//instances/instance"))
    return bool(refs and kind+"1" not in names and all(owners[n]>1 for n in refs))


def slots(doc):
    candidates = unseen.slots(doc)
    for x in candidates:
        x["hints"] = _hints(x)
        if x["basis"]=="temporary" and _first_discrete(doc,x["kind"]):
            x.update(ref=x["kind"]+"1",basis="first discrete hypothesis")
    return candidates


def scan(data):
    initial = unseen.scan(data)
    doc = anchors.parse_pair(data)
    if any(r["slot"] and not r["ref"] for r in initial):
        candidates = slots(doc)
        for r in initial:
            if r["slot"] and not r["ref"]:
                hits = [v for v in candidates if sorted(v["nets"])==r["nets"]
                        and v["t"]==r["slot"]["brd"]]
                if len(hits)==1 and hits[0]["basis"]=="first discrete hypothesis":
                    r.update(ref=hits[0]["ref"],basis=hits[0]["basis"],alarm=True)
    return initial+_returns(doc,initial)


def _bank(ref, p, facts, nets):
    """Non-orphan only. Never extract values from the library or package string."""
    values = []
    for row in facts.get("passives",[]):
        if len(row)!=7 or row[0]==ref or not row[0].startswith("C") or row[4]!=p["pkg"]:
            continue
        a,b = row[5:]
        if any(v[2]!=[v[1]] for v in (a,b)):
            return None
        q = quantity(row[1],"C")
        if not q or q != quantity(row[2],"C"):
            return None
        values.append((q,{a[1],b[1]}==nets))
    if len(values)>=3 and any(same for _,same in values) and len({q for q,_ in values})==1:
        return values[0][0]


def rating(ref,part,facts,guess,others,options):
    """A veto is binding, not an invitation to fall back to a generic estimate."""
    nets = {n for n,_ in part["pads"].values()}
    if len(nets)==2 and all(ground(n) for n in nets):
        return None,"veto: ground domains require an explicit link impedance"
    if len(options)==1:
        x = options[0]
        if (x["ref"]!=ref or x["kind"]!=ref[:1] or x["pkg"]!=part["pkg"]
                or set(x["nets"])!=nets or len(nets)!=2):
            return None,"veto: target geometry conflict"
        hints = x.get("hints") or (_hints(x) if "links" in x else {})
        if hints.get("direct") and hints.get("floatingLabel"):
            return None,"veto: direct pin and detached label leave drawing orientation unresolved"
        if ref.startswith("R") and x.get("basis")=="first discrete hypothesis":
            if any(pin in {"A","K","ANODE","CATHODE"} and net in nets
                   for _,_,pins in facts.get("devices",[]) for pin,net in pins):
                return None,"veto: indicator current unspecified"
        if ref.startswith("C") and any(ground(n) for n in nets) and guess:
            bank = _bank(ref,part,facts,nets)
            if bank and guess.get("role")=="decoupling":
                preferred = Fraction(str(guess["preferred"]))
                if preferred and max(bank/preferred,preferred/bank)>=8:
                    # A coherent same-package group and the second masked alternative
                    # can support a proposal. Never silently default to a typical 100 nF.
                    if (guess.get("low",1) <= bank <= guess.get("high",0)
                        and any(q==bank and role=="decoupling" and basis!="weak" and source=="other"
                                for q,role,basis,source in (others or []))):
                        return bank,"parallel bank and competing masked hypothesis"
                    return None,"veto: decoupling bank disagrees with the generic estimate"
    return unseen.rating(ref,part,facts,guess,others,options)
