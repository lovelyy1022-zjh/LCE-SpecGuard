"""Pure solver. Executed with Python -I -S. The sole input is one visible circuit view."""
from collections import Counter, defaultdict
from itertools import combinations, product
import json
from math import dist
import re
import sys


def rail(net):
    tag = net.upper()
    if tag in {"GND", "AGND", "DGND", "VSS", "0"}:
        return "return"
    if re.fullmatch(r"(?:VCC|VDD|AVCC|AVDD|VBAT|VIN|VUSB|\+?\d+(?:[.]\d+)?V\d*)",tag):
        return "supply"
    return None


def wire_contacts(view):
    occupied = {tuple(p) for p in view["occupied"]}
    known = defaultdict(set)
    for x,y,n in view["pins"]:
        occupied.add((x,y))
        if n:
            known[x,y].add(n)
    degree = Counter()
    labels = defaultdict(set)
    for wire in view["wires"]:
        line = wire["line"]
        if not line or len(line)%4:
            raise ValueError("invalid wire segments")
        points = list(zip(line[::2],line[1::2]))
        degree.update(points)
        group = set().union(*(known[p] for p in points))
        if wire["net"]:
            group.add(wire["net"])
        for point in points:
            labels[point].update(group)
    return sorted((next(iter(labels[p])),p) for p in degree
                  if degree[p]==1 and p not in occupied and len(labels[p])==1)


def board_contacts(view):
    busy = view["padViaCenters"]
    sites = defaultdict(set)
    for row in view["tracks"]:
        if not row["net"]:
            continue
        for p in (row["a"],row["b"]):
            if all(dist(p,q)>1 for q in busy):
                sites[row["net"]].add(tuple(p))
    return sites


def pose(p,q,template,slack):
    """Match a symmetric pair of terminals under right-angle rotations."""
    if p==q:
        return None
    a,b = template["offsets"]
    if dist(a,(-b[0],-b[1]))>2*slack:
        return None
    center = [round((x+y)/2,4) for x,y in zip(p,q)]
    target = [p[i]-center[i] for i in (0,1)]
    x,y = a
    for turn in range(4):
        if dist((x,y),target)<=slack:
            angle = (template["rotation"]+turn*90)%360
            return [*center,angle if angle<=180 else angle-360]
        x,y = -y,x
    return None


def relation(peer, pair, peers):
    """Recognize a mirrored supply divider or two branches across a common resistor."""
    own = set(peer["nets"])
    joint = pair & own
    if len(pair)!=2 or len(own)!=2 or len(joint)!=1:
        return None
    shared, = joint
    left, = pair - joint
    right, = own - joint
    if not all((shared,left,right)) or rail(shared):
        return None
    same_index = peer["nets"].index(shared)
    if peer["family"]=="R" and {rail(left),rail(right)}=={"return","supply"}:
        # Bias divider. Opposite terminals of the two resistors meet at the common node.
        return "supply_divider", shared, 1-same_index, None
    if peer["family"]=="C" and not rail(left) and not rail(right):
        bridges = sorted(t["ref"] for t in peers if t["family"]=="R" and
                         set(t["nets"])=={left,right})
        if len(bridges)==1:
            # Parallel orientation of the two nonpolar capacitors is a heuristic.
            return "paired_capacitors", shared, same_index, bridges[0]
    return None


def unique_gap(refs, family):
    used = sorted({int(x[1:]) for x in refs if re.fullmatch(family+r"[1-9][0-9]*",x)})
    holes = [a+1 for a,b in zip(used,used[1:]) if b-a==2]
    if len(holes)!=1 or any(b-a>2 for a,b in zip(used,used[1:])):
        return None
    return family+str(holes[0])


def candidates(view):
    peers = view["templates"]
    wires = wire_contacts(view)
    board = board_contacts(view)
    for (m,p),(n,q) in combinations(wires,2):
        if m==n:
            continue
        pair={m,n}
        for t in peers:
            evidence=relation(t,pair,peers)
            if not evidence:
                continue
            kind, shared, index, link = evidence
            mapping=[m,n]
            points=[p,q]
            if mapping[index]!=shared:
                mapping.reverse()
                points.reverse()
            symbol=pose(*points,t["symbol"],.01)
            if not symbol:
                continue
            for a,b in product(*(board[net] for net in mapping)):
                land=pose(a,b,t["land"],.2)
                if land:
                    yield dict(family=t["family"],part=t["part"],footprint=t["footprint"],
                               value=t["value"],peer=t["ref"],nets=dict(zip(t["numbers"],mapping)),
                               schematic=symbol,pcb=land,layer=t["layer"],
                               evidence=dict(kind=kind,bridge=link,
                                             schematic=[list(r) for r in points],pcb=[list(a),list(b)]))


def solve(view):
    if set(view)!={"symbols","footprints","templates","pins","occupied","padViaCenters","wires","tracks"}:
        raise ValueError("unexpected evidence")
    wanted = lambda rows:{r for r in rows if re.fullmatch(r"[RC][1-9][0-9]*",r)}
    refs=wanted(view["symbols"])
    if refs!=wanted(view["footprints"]):
        return dict(status="review",reason="one-sided discrepancy",actions=[])
    choices=list(candidates(view))
    if not choices:
        return dict(status="no_action",actions=[])
    # Multiple matching values, orderings or footprints for one region are unsafe.
    families=Counter(c["family"] for c in choices)
    used=set()
    actions=[]
    for proposal in choices:
        family=proposal.pop("family")
        ref=unique_gap(refs,family)
        sites={(side,*p) for side in ("schematic","pcb") for p in proposal["evidence"][side]}
        if not ref or families[family]!=1 or used & sites:
            return dict(status="review",reason="ambiguous reference or placement",actions=[])
        used.update(sites)
        actions.append(dict(ref=ref,**proposal))
    return dict(status="proposed",actions=sorted(actions,key=lambda a:a["ref"]))


if __name__=="__main__":
    request=json.loads(sys.stdin.buffer.read())
    sys.stdout.buffer.write(json.dumps(solve(request),allow_nan=False).encode())
