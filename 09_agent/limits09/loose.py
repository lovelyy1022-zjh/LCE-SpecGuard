"""Post-score read-only vacancy warnings. No baseline, repair plan, model or file access."""
from collections import Counter, defaultdict
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"arbiter09"))
from unseen import remnant, _sheets
from geo_rebuild import anchors, point, xy


def _pitches(doc):
    """Accept a two-pin drawing without a prefix if placed passive symbols corroborate it."""
    used = defaultdict(set)
    for p in doc["sch"].findall(".//parts/part"):
        key = p.get("library"),p.get("deviceset")
        used[key].add(p.get("name",""))
    pitches = defaultdict(set)
    for lib in doc["sch"].findall(".//schematic/libraries/library"):
        symbols = {s.get("name"):s.findall("pin") for s in lib.findall("symbols/symbol")}
        for ds in lib.findall("devicesets/deviceset"):
            gates = ds.findall("gates/gate")
            if len(gates)!=1:
                continue
            pins = symbols.get(gates[0].get("symbol"),[])
            if len(pins)!=2:
                continue
            members = used[lib.get("name"),ds.get("name")]
            passive = ds.get("prefix") in {"R","C"} or (
                members and all(re.fullmatch(r"[RC]\d+[A-Za-z]?",name) for name in members))
            if not passive:
                continue
            a,b = map(xy,pins)
            if a!=b and (a[0]==b[0] or a[1]==b[1]):
                size = round(abs(a[0]-b[0])+abs(a[1]-b[1]),4)
                pitches[size].add("installed" if members else "unused")
    return pitches


def _nodes(page):
    # Re-index all incidence, including the shared terminal of a surviving
    # component and complete junctions which can hide a removed branch.
    free = remnant._terminals(page)
    evidence = defaultdict(list)
    for net in page["sch"].findall(".//nets/net"):
        for seg in net.findall("segment"):
            labels = {point(*xy(x)) for x in seg.findall("label")}
            ends = Counter(p for wire in seg.findall("wire") for p in remnant._vertices(wire))
            dots = {point(*xy(x)) for x in seg.findall("junction")}
            for pt in ends.keys()|dots:
                tag = "shared"
                if pt in free and free[pt][1] is seg and pt not in labels and ends[pt]==1:
                    tag = free[pt][2]
                evidence[pt].append((net.get("name"),tag))
    for pt,(name,seg,tag,_) in free.items():
        if tag=="direct":
            evidence[pt].append((name,tag))
    return {p:v[0] for p,v in evidence.items() if len(v)==1}


def inspect(data):
    """Only emit review reasons. A possible missing part is never a writable candidate."""
    doc = anchors.parse_pair(data)
    shapes = _pitches(doc)
    issues = set()
    _, copper = remnant._routes(doc)
    leaves = {name for layer in copper.values() for name,degree,_ in layer.values() if degree==1}
    pinless = {net.get("name") for net in doc["sch"].findall(".//nets/net")
               for seg in net.findall("segment") if seg.find("wire") is not None
               and seg.find("pinref") is None}
    for sig in doc["brd"].findall(".//signals/signal"):
        if sig.get("name") in pinless and not sig.findall("contactref") and sig.findall("wire"):
            issues.add("routed net without contacts and pinless segment")
    for page in _sheets(doc):
        nodes = _nodes(page)
        for (x,y),(n,a) in nodes.items():
            if a=="shared":
                continue
            for pitch,sources in shapes.items():
                for dx,dy in ((pitch,0),(-pitch,0),(0,pitch),(0,-pitch)):
                    m,b = nodes.get(point(x+dx,y+dy),(None,None))
                    if not m or n==m:
                        continue
                    pair = {m,n}
                    tags = {a,b}
                    unused = "unused" in sources
                    # A labelled stub alone is conventional. Require a second
                    # independent indication at exactly the symbol pitch.
                    if "direct" in tags and pair <= leaves:
                        issues.add("isolated pin and two unoccupied routed terminals")
                    if b!="shared" and "wire" in tags and (
                            "direct" in tags or pair & pinless or
                            ("stub" in tags and len(tags)==2)):
                        issues.add("detached branch at embedded symbol spacing")
                    if unused and pair & leaves and ("wire" in tags or
                            (a==b=="stub" and pair<=leaves)):
                        issues.add("unused two-terminal definition with free copper and schematic branch")
    return sorted(issues)
