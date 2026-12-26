"""Reconstruct physical connectivity from KiCad's cached zone copper, never its outline."""
from collections import Counter, defaultdict
from dataclasses import dataclass
import argparse
import hashlib
import json
import math
from pathlib import Path

import sexpdata
from shapely import STRtree, affinity, make_valid, union_all, line_merge
from shapely.geometry import LineString, Point, Polygon, box


def nodes(obj, name):
    return [x for x in obj if isinstance(x,list) and x and str(x[0]) == name]


def field(obj, name, default=()):
    values = nodes(obj, name)
    return values[0][1:] if values else default


def pos(obj, tag="at"):
    coords = field(obj, tag)
    return tuple(map(float, coords[:2]))


def placement(local, origin, angle):
    rad = math.radians(-angle)
    c, s = math.cos(rad), math.sin(rad)
    x, y = local
    return origin[0]+x*c-y*s, origin[1]+x*s+y*c


@dataclass
class Piece:
    layer: str
    net: str
    shape: object
    kind: str
    barrel: int = -1


def area_parts(g):
    if g.is_empty:
        return
    if g.geom_type == "Polygon":
        if g.area > 1e-12:
            yield g
    elif hasattr(g, "geoms"):
        for child in g.geoms:
            yield from area_parts(child)


def pad_outline(pad, center):
    kind = str(pad[3])
    w,h = pos(pad,"size")
    if kind == "circle":
        return Point(center).buffer(w/2,quad_segs=32)
    if kind == "oval":
        r = min(w,h)/2
    elif kind == "rect":
        r = 0
    elif kind == "roundrect":
        r = min(w,h)*float(field(pad,"roundrect_rratio",[0])[0])
    else:
        raise ValueError("unsupported pad shape "+kind)
    x,y = w/2-r,h/2-r
    if r and min(x,y)==0:
        core = Point(0,0) if x==y else LineString([(-x,-y),(x,y)])
    else:
        core = box(-x,-y,x,y)
    poly = core.buffer(r,quad_segs=24) if r else core
    at = field(pad,"at")
    a = float(at[2]) if len(at)>2 else 0
    return affinity.translate(affinity.rotate(poly,-a,origin=(0,0)),*center)


def zone_pieces(pts):
    # The cache uses zero-width, doubled bridges for holes. Keep only the actual area.
    poly = Polygon(pts)
    yield from area_parts(make_valid(poly) if not poly.is_valid else poly)


def graph(pieces):
    """Layer-local copper edges and plated barrels. Coordinates are millimetres."""
    parent = list(range(len(pieces)))
    def root(k):
        while parent[k]!=k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k
    def join(i,j):
        parent[root(i)] = root(j)

    layers, barrels = defaultdict(list), {}
    for i,part in enumerate(pieces):
        layers[part.layer].append(i)
        if part.barrel >= 0:
            join(i, barrels.setdefault(part.barrel,i))
    cross = set()
    touch = defaultdict(list)
    contacts = 0
    for ids in layers.values():
        shapes = [pieces[k].shape for k in ids]
        tree = STRtree(shapes)
        for a,b in tree.query(shapes,predicate="intersects").T:
            if a>=b:
                continue
            i,j = ids[a],ids[b]
            u,v = pieces[i],pieces[j]
            common = u.shape.intersection(v.shape)
            if common.area < 1e-12 and common.length < 1e-7:
                continue
            join(i,j)
            if u.net and v.net and u.net!=v.net:
                cross.add(tuple(sorted([u.net,v.net])))
            for x,y in ((i,j),(j,i)):
                if pieces[x].kind=="fill" and pieces[y].kind!="fill":
                    contacts+=1
                    if pieces[y].kind=="pad":
                        touch[y].append(pieces[x].shape)

    nets, groups = defaultdict(set),defaultdict(set)
    for i,part in enumerate(pieces):
        groups[root(i)].add(part.kind)
        if part.kind=="pad" and part.net:
            nets[part.net].add(root(i))
    # Estimate separated spokes on a ring just outside the pad.
    spoke = 0
    for i,zones in touch.items():
        ring = pieces[i].shape.buffer(.04).boundary
        copper = union_all(zones)
        cut = line_merge(ring.intersection(copper))
        if 0 < cut.length < .85*ring.length and len(getattr(cut,"geoms",())) >= 2:
            spoke+=1
    spans = defaultdict(set)
    for i,p in enumerate(pieces):
        if p.net:
            spans[root(i)].add(p.net)
    return dict(components=len(groups), crossNetPairs=len(cross), fillContacts=contacts,
                mixedComponents=sum(len(nets)>1 for nets in spans.values()),
                floatingFillGroups=sum("fill" in g and "pad" not in g for g in groups.values()),
                padFillTouches=len(touch), apparentSpokePads=spoke,
                emptyIslands=sum(g=={"fill"} for g in groups.values()),
                disconnectedPadNets=sum(len(k)>1 for k in nets.values()),
                missingPadLinks=sum(len(k)-1 for k in nets.values()))


def geometry(raw):
    board = sexpdata.loads(raw.decode("utf-8-sig"))
    if str(board[0])!="kicad_pcb":
        raise ValueError("KiCad board required")
    layers = [x[1] for x in field(board,"layers") if x[1].endswith(".Cu")]
    names = {x[1]:x[2] for x in nodes(board,"net")}
    pieces = []
    drills = defaultdict(list)
    stats = Counter()

    def net(x):
        code = field(x,"net",[0])[0]
        if code and code not in names:
            raise ValueError("missing net declaration")
        return names[code] if code else ""

    def add(x,layer,kind,g,barrel=-1):
        if layer not in layers:
            raise ValueError("unknown layer")
        pieces.append(Piece(layer,net(x),g,kind,barrel))

    if nodes(board,"arc"):
        raise ValueError("unsupported track arcs")
    for t in nodes(board,"segment"):
        a,b = pos(t,"start"),pos(t,"end")
        width, = field(t,"width")
        add(t,field(t,"layer")[0],"trace",LineString([a,b]).buffer(width/2,quad_segs=24))

    def drilled(x,layers,center):
        drill = field(x,"drill")
        if len(drill)!=1 or not isinstance(drill[0],(int,float)):
            raise ValueError("unsupported drill")
        for layer in layers:
            drills[layer].append(Point(center).buffer(drill[0]/2,quad_segs=24))

    def check_layers(x):
        if str(field(x,"remove_unused_layers",["no"])[0])=="yes" or nodes(x,"padstack"):
            raise ValueError("unsupported unused layer removal or pad stack")

    barrel = 0
    for v in nodes(board,"via"):
        check_layers(v)
        a,b = sorted(layers.index(k) for k in field(v,"layers"))
        span = layers[a:b+1]
        center = pos(v)
        drilled(v,span,center)
        for layer in span:
            add(v,layer,"via",Point(center).buffer(field(v,"size")[0]/2,quad_segs=24),barrel)
        barrel+=1
    stats["vias"] = barrel
    for f in nodes(board,"footprint"):
        at = field(f,"at")
        for p in nodes(f,"pad"):
            check_layers(p)
            center = placement(pos(p),pos(f),float(at[2]) if len(at)>2 else 0)
            plated = str(p[2])=="thru_hole"
            if str(p[2])=="np_thru_hole":
                drilled(p,layers,center)
                continue
            active = field(p,"layers")
            if "*.Cu" not in active and not set(active).intersection(layers):
                continue
            g = pad_outline(p,center)
            if plated:
                if "*.Cu" not in active:
                    raise ValueError("nonstandard drill span")
                drilled(p,layers,center)
                barrel+=1
            for layer in layers:
                if layer in active or "*.Cu" in active:
                    add(p,layer,"pad",g,barrel if plated else -1)
            stats["pads"]+=1
    if any(nodes(f,"zone") for f in nodes(board,"footprint")):
        raise ValueError("unsupported footprint zones")
    for zone in nodes(board,"zone"):
        if nodes(zone,"keepout"):
            continue
        filled = nodes(zone,"filled_polygon")
        if not filled or str(field(zone,"filled_areas_thickness",["no"])[0])=="yes":
            raise ValueError("missing filled copper or unsupported legacy thickness")
        teardrop = any(nodes(attr,"teardrop") for attr in nodes(zone,"attr"))
        stats["teardrops" if teardrop else "zones"]+=1
        for fp in filled:
            layer, = field(fp,"layer")
            pts = [xy[1:] for group in nodes(fp,"pts") for xy in nodes(group,"xy")]
            stats["cachedPolygons"]+=1
            for g in zone_pieces(pts):
                add(zone,layer,"drop" if teardrop else "fill",g)
    if not stats["zones"]:
        raise ValueError("no ordinary cached copper pours")
    for root,tags in ([(board,("gr_arc","gr_line","gr_text","gr_poly","gr_rect","gr_circle"))]+
                      [(f,("fp_arc","fp_line","fp_text","fp_poly","fp_rect","fp_circle","property"))
                       for f in nodes(board,"footprint")]):
        for tag in tags:
            for obj in nodes(root,tag):
                if field(obj,"layer",[""])[0] in layers:
                    stats["excludedCopperGraphics"]+=1
    final = []
    indexes = {k:STRtree(d) for k,d in drills.items()}
    for p in pieces:
        g = p.shape
        if p.layer in indexes:
            hits = indexes[p.layer].query(g,predicate="intersects")
            if len(hits):
                g = g.difference(union_all([drills[p.layer][k] for k in hits]))
        for part in area_parts(g):
            final.append(Piece(p.layer,p.net,part,p.kind,p.barrel))
    return final,dict(stats)


def clearance_trial(pieces):
    """Cut a local relief in a private geometry copy, without moving any trace or pad."""
    candidates = []
    for pad in pieces:
        if pad.kind != "pad" or not pad.net:
            continue
        touched = [(i,x) for i,x in enumerate(pieces) if x.kind == "fill" and x.net == pad.net
                   and x.layer == pad.layer and pad.shape.intersects(x.shape)]
        if touched:
            candidates.append((pad,touched))
    if not candidates:
        return None
    pad, touched = min(candidates, key=lambda row:(row[0].layer,row[0].shape.bounds))
    # A ring extends beyond the original copper pad by 0.10 mm.
    hole = pad.shape.buffer(.10)
    modified = list(pieces)
    for i,old in touched:
        modified[i] = None
        for g in area_parts(old.shape.difference(hole)):
            modified.append(Piece(old.layer,old.net,g,"fill"))
    after = graph([p for p in modified if p is not None])
    return dict(marginMM=.10,layer=pad.layer,regionsTouched=len(touched),
                disconnectedPadNets=after["disconnectedPadNets"],missingPadLinks=after["missingPadLinks"])


def analyze(path):
    raw = Path(path).read_bytes()
    pieces, counts = geometry(raw)
    actual = graph(pieces)
    without = graph([p for p in pieces if p.kind!="fill"])
    return dict(sha256=hashlib.sha256(raw).hexdigest(),counts=counts,withFill=actual,
                withoutFill=without,localClearance=clearance_trial(pieces),releaseReady=False)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("board",type=Path)
    args=parser.parse_args()
    print(json.dumps(analyze(args.board),indent=2))