"""Preview an isolated reference or regulator bypass from its two surviving nets."""
from fractions import Fraction
from math import dist, hypot
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"oneside09"))
from single_inputs import analyze
import landing_single as base
import device_limits as dl
import thru
from geo_rebuild import alternatives, point, pose, templates, xy
from joint_scan import gate, marked


def _roles(facts, parts):
    devices = facts["devices"]
    for ds, mark, pins in devices:
        if dl._models(ds, mark, r"PIC32MX[12]\d\dF\d+[BCD](?:[-/].*)?"):
            pin, mode, q = "VCAP", "core regulator", 10000000
        elif dl._models(ds, mark, r"(?:AT)?MEGA\d+[A-Z]*(?:[-/].*)?"):
            pin, mode, q = "AREF", "ADC reference", 100000
        else:
            continue
        n = dl._pin(pins, pin)
        g = dl._pin(pins, "GND", "VSS")
        if (not n or not g or not base.vacancy.ground(g) or n == g
                or sum(x == n for _, _, bank in devices for _, x in bank) != 1
                or any(n in dl.wires(p) for p in parts.values())):
            continue
        yield n, g, mode, q


def _binding(doc, slot):
    """Recover a managed package URN only through a unique embedded binding."""
    lib, ds, dev = slot["model"]
    devices = [v for l in doc["sch"].findall(".//schematic/libraries/library") if l.get("name") == lib
               for d in l.findall("devicesets/deviceset") if d.get("name") == ds
               for v in d.findall("devices/device") if v.get("name","") == dev]
    if len(devices) != 1 or devices[0].get("package") != slot["pkg"]:
        return False
    urns = devices[0].findall("package3dinstances/package3dinstance")
    if len(urns) > 1:
        return False
    if urns:
        urn = urns[0].get("package3d_urn")
        if not urn:
            return False
        for key in ("part", "element"):
            slot[key].set("package3d_urn", urn)
    return True


def _occupied(doc, packages, layer):
    for e in doc["brd"].findall(".//elements/element"):
        pkg, = packages[e.get("library"), e.get("package")]
        for pad in pkg.findall("smd")+pkg.findall("pad"):
            if pad.tag == "smd":
                side = pad.get("layer")
                if "M" in e.get("rot",""):
                    side = {"1":"16","16":"1"}.get(side)
                if side != layer:
                    continue
            yield pose(xy(pad), e, xy(e)), max(
                hypot(float(pad.get("dx",0)),float(pad.get("dy",0)))/2,
                float(pad.get("diameter",0))/2, float(pad.get("drill",0))/2+.15)
    for node in doc["brd"].findall(".//signal/via")+doc["brd"].findall(".//plain/hole"):
        yield xy(node), max(float(node.get("diameter",0))/2, float(node.get("drill",0))/2+.15)


def _window(doc, layer, net, p, pad, tr, blocks):
    # Restrict this exception to a rectangular plane and an axis-aligned pad.
    if pad.get("rot","R0") not in ("R0","R180","R90","R270"):
        return False
    w,h = float(pad.get("dx"))/2, float(pad.get("dy"))/2
    if (tr.endswith(("90","270"))) != (pad.get("rot","R0") in ("R90","R270")):
        w,h = h,w
    corners = [(p[0]+a*(w+.12), p[1]+b*(h+.12)) for a in (-1,1) for b in (-1,1)]
    shapes = [(s.get("name"), t) for s in doc["brd"].findall(".//signals/signal")
              for t in s.findall("polygon") if t.get("layer") == layer]
    if len(shapes) != 1 or shapes[0][0] != net:
        return False
    poly = shapes[0][1]
    vertices = [xy(x) for x in poly.findall("vertex")]
    if (len(vertices) != 4 or len({x for x,y in vertices}) != 2
            or len({y for x,y in vertices}) != 2 or poly.get("pour","solid") != "solid"
            or any(not base.vacancy._polygon(q, poly, 0) for q in corners)):
        return False
    radius = hypot(w,h)+.12
    if any(dist(q,p) <= r+radius for q,r in blocks):
        return False
    for sig in doc["brd"].findall(".//signals/signal"):
        if sig.get("name") != net:
            for wire in sig.findall("wire"):
                if wire.get("layer") == layer and (float(wire.get("curve",0))
                        or base.vacancy._edge(p, *base.remnant._vertices(wire))
                        <= radius+float(wire.get("width",0))/2):
                    return False
    return True


def _landings(doc, packages, layers, pair):
    _, pads, free = thru._copper(doc)
    for model in thru._models(doc, packages):
        if model["kind"] != "C":
            continue
        links = model["mapping"]
        for center,tr,a,b in alternatives(pads, [x[3] for x in links]):
            if (a[0],b[0]) != pair or a[1] != 1:
                continue
            if all(free(x[0], x[2], model["pads"][link[1]]) for x,link in zip((a,b),links)):
                yield dict(model, t=center, tr=tr, drilled=True, plane=False, leaves=1+int(b[1]==1))
    tails = base._tails(doc, layers).get(pair[0], [])
    for kind,part,inst,element,links in templates(doc,packages):
        if kind != "C":
            continue
        pkg, = packages[element.get("library"),element.get("package")]
        if len(pkg.findall("smd")) != 2 or pkg.findall("pad"):
            continue
        pads = {v.get("name"):v for v in pkg.findall("smd")}
        for layer,a,b in tails:
            blocks = list(_occupied(doc,packages,layer))
            for deg in (0,90,180,270):
                tr = ("MR" if layer == "16" else "R")+str(deg)
                x,y = pose(links[0][3], {"rot":tr}, (0,0))
                center = point(a[0]-x, a[1]-y)
                ret = pose(links[1][3], {"rot":tr}, center)
                if ((ret[0]-a[0])*(a[1]-b[1]) != (ret[1]-a[1])*(a[0]-b[0]) or
                        (ret[0]-a[0])*(a[0]-b[0])+(ret[1]-a[1])*(a[1]-b[1]) <= 0):
                    continue
                pad = pads[links[0][1]]
                radius = hypot(float(pad.get("dx")),float(pad.get("dy")))/2
                if any(dist(q,a) <= r+radius for q,r in blocks):
                    continue
                if not _window(doc, layer, pair[1], ret, pads[links[1][1]], tr, blocks):
                    continue
                yield dict(part=part, inst=inst, element=element, mapping=links, pkg=element.get("package"),
                           model=(part.get("library"),part.get("deviceset"),part.get("device","")),
                           t=center, tr=tr, drilled=False, plane=True, leaves=1)


def _extra(state):
    facts, parts, doc = analyze(state)
    if len(doc["sch"].findall(".//sheets/sheet")) != 1:
        return None
    roles = list(_roles(facts, parts))
    if not roles:
        return None
    damaged = dl.disputed(doc)
    drawing = base.remnant._terminals(doc)
    packages, layers = base.remnant._routes(doc)
    candidates = []
    for n,g,mode,q in roles:
        if damaged.intersection((n,g)):
            continue
        signals = [s for s in doc["brd"].findall(".//signals/signal") if s.get("name")==n]
        if len(signals) != 1 or len(signals[0].findall("contactref")) != 1:
            continue
        for slot in _landings(doc,packages,layers,(n,g)):
            links = slot["mapping"]
            if (not re.fullmatch(r"C(?:AP(?:ACITOR)?)?(?:[-_](?:US|EU))?",slot["model"][1],re.I)
                    or [p[0] for p in links] != ["1","2"] or not _binding(doc,slot)):
                continue
            for center,rot,a,b in alternatives(drawing,[x[2] for x in links]):
                # Pin 1 on the function net is a convention, not a proof.
                if (a[0],b[0],a[2],b[2]) != (n,g,"wire","wire"):
                    continue
                if any(dist(center,xy(i)) < .15 for i in doc["sch"].findall(".//instances/instance")):
                    continue
                logical = [(k,pad,row[0],row[1]) for (k,pad,*_),row in zip(links,(a,b))]
                candidates.append(dict(slot,center=center,rot=rot,links=logical,nets=(n,g),mode=mode,q=q))
    if len(candidates) != 1:
        return None
    slot, = candidates
    if base._options(doc):
        return None
    ref = base.rebuild._ref(doc,"C")
    if not ref:
        return None
    q = slot["q"]
    copy = gate.assemble(doc,{},dict(slot,ref=ref,value=marked(Fraction(q),"C")))
    added = analyze(copy)[1][ref]
    if not dl.joined(added) or dl.wires(added) != set(slot["nets"]) or dl.value(added) != q:
        return None
    info = dict(ref=ref, reason=slot["mode"], unique=False, q=q, candidateCount=1,
                alternatives=[q], returnOutline=slot["plane"], drilled=slot["drilled"],
                conventionalOrigin=True, sharedJunction=False, freeEnds=slot["leaves"],
                geometry="drilled endpoints" if slot["drilled"] else "axial plane hypothesis",
                nominal="manufacturer example", inverse=True)
    return copy,info


def valid(before, after, ops):
    """Keep prior audit and separately replay the prefix and conditional addition."""
    try:
        if base.valid(before,after,ops):
            return True
        if sum(s.startswith("lost:") for s in ops) != 1 or base.verify_delta(before,after,ops):
            return False
        changes, ref = base.coupled.cycle.changes(after,ops)
        prefix = before
        if changes:
            prefix = gate.assemble(analyze(before)[2],changes,None)
            if not base.valid(before,prefix,list(changes)):
                return False
        result = _extra(prefix)
        return bool(result and result[1]["ref"] == ref and result[0] == after)
    except base._INVALID:
        return False


def propose(state, prior):
    copy,info = base.propose(state,prior)
    if copy:
        return copy,dict(info, geometry="prior paired audit",
                         nominal="prescribed" if info["unique"] else "hypothesis")
    try:
        extra = _extra(state)
        if extra and valid(state,extra[0],["lost:"+extra[1]["ref"]]):
            return extra
    except base._INVALID:
        pass
    return None,dict(info,geometry="unconfirmed",nominal="unconfirmed")
