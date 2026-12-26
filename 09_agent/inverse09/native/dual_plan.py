"""Infer centers and rotations from residual terminals plus a placement-free parts list."""
from collections import Counter, defaultdict
from itertools import product
from math import dist
import re

from dual_fixture import need


def tagged(rows, name):
    result = [r for r in rows if r["designator"]==name]
    need(len(result)==1, "ambiguous component")
    return result[0]


def own(pcb, part):
    key = part["primitiveId"]
    # The native reader sometimes omits componentId. Concatenated identifiers
    # e36e5 and e360e5 have distinct owners, so use the longest matching key.
    owners = sorted((c["primitiveId"] for c in pcb["components"]), key=len, reverse=True)
    def owner(pad):
        return pad.get("componentId") or next((k for k in owners if pad["primitiveId"].startswith(k)),None)
    return [p for p in pcb["pads"] if owner(p)==key]


def nodes(state, name):
    rows = [r for r in state["sch"]["netlist"]["rows"] if r["designator"]==name]
    values = {str(p["pinNumber"]):p["net"] for p in rows}
    need(len(rows)==len(values)==2 and all(values.values()), "unknown pin nets")
    return values


def parts_list(state):
    """Export only two-terminal R/C identity and connectivity. No object identifiers or coordinates."""
    manifest = []
    for row in state["sch"]["components"]:
        ref = row.get("designator") or ""
        if not re.fullmatch(r"[RC][1-9][0-9]*",ref) or len(row["pins"])!=2:
            continue
        pcb = tagged(state["pcb"]["components"],ref)
        pin_nets = nodes(state,ref)
        need(row["footprint"]==pcb["footprint"] and
             {str(t["padNumber"]):t["net"] for t in pcb["pads"]}==pin_nets,
             "assembly mismatch")
        manifest.append(dict(ref=ref, part=row["componentName"], footprint=row["footprint"],
                             value=row["value"], nets=pin_nets))
    return sorted(manifest,key=lambda r:r["ref"])


def xy(p):
    return p["x"],p["y"]


def wire_ends(state):
    """Use surviving circuit symbols to identify unnamed wire nets."""
    sch = state["sch"]
    occupied = {xy(p) for p in sch["netFlags"]}
    known = defaultdict(set)
    pins = {(p["designator"],str(p["pinNumber"])):p["net"] for p in sch["netlist"]["rows"]}
    for part in sch["components"]:
        for p in part["pins"]:
            occupied.add(xy(p))
            net = pins.get((part["designator"],str(p["pinNumber"])))
            if net:
                known[xy(p)].add(net)
    result = defaultdict(set)
    for wire in sch["wires"]:
        raw = wire["line"]
        need(len(raw)%4==0, "non-segment wire")
        counts = Counter(zip(raw[::2],raw[1::2]))
        labels = set().union(*(known[p] for p in counts))
        if wire["net"]:
            labels.add(wire["net"])
        if len(labels)==1:
            net, = labels
            result[net].update(p for p,n in counts.items() if n==1 and p not in occupied)
    return result


def copper_ends(state):
    pcb = state["pcb"]
    busy = [xy(x) for x in pcb["pads"]+pcb["vias"]]
    # A lost through-hole pad may have joined two or three segments. Keep the
    # uncovered vertices as candidates, but accept only a unique matched pair.
    endpoints = {(line["net"],line[p+"X"],line[p+"Y"]) for line in pcb["lines"]
                 for p in ("start","end")}
    result = defaultdict(set)
    for net,x,y in endpoints:
        if net and all(dist((x,y),t)>1 for t in busy):
            result[net].add((x,y))
    return result


def align(contacts, numbers, nets, offsets, initial, tol):
    """Symmetric two-terminal symbols and through-hole footprints only."""
    first, second = numbers
    wanted = [contacts.get(nets[n],()) for n in numbers]
    found = set()
    for p,q in product(*wanted):
        if p==q:
            continue
        center = tuple(round((a+b)/2,4) for a,b in zip(p,q))
        delta = tuple(a-b for a,b in zip(p,center))
        a,b = offsets[first]
        need(dist((a,b),tuple(-x for x in offsets[second])) <= 2*tol, "asymmetric package")
        for turn in range(4):
            if dist(delta,(a,b))<=tol:
                angle = (initial+90*turn)%360
                found.add((*center,angle if angle<=180 else angle-360))
            a,b = -b,a
    return found


def infer(assembly, damaged):
    sch,pcb = damaged["sch"],damaged["pcb"]
    need(assembly and len({r["ref"] for r in assembly})==len(assembly),"invalid parts list")
    available = [{p["designator"] for p in side["components"]} for side in (sch,pcb)]
    wires, tracks = wire_ends(damaged), copper_ends(damaged)
    plan = []
    for r in assembly:
        ref = r["ref"]
        present = [ref in side for side in available]
        need(all(present) or not any(present),"single-sided mismatch")
        if any(present):
            continue
        need(r["part"] and r["value"] and len(set(r["nets"].values()))==2,"unknown identity")
        numbers = sorted(r["nets"])
        alternatives = []
        for peer in sch["components"]:
            if ((peer.get("componentName"),peer.get("value"),peer.get("footprint"))
                != (r["part"],r["value"],r["footprint"]) or peer.get("mirror")):
                continue
            template = tagged(pcb["components"],peer["designator"])
            need(template["footprint"]==r["footprint"],"mismatched template")
            pins = {str(p["pinNumber"]):(p["x"]-peer["x"],p["y"]-peer["y"]) for p in peer["pins"]}
            pads = {str(p["padNumber"]):(p["x"]-template["x"],p["y"]-template["y"])
                    for p in own(pcb,template) if p["layer"]==12}
            need(sorted(pins)==sorted(pads)==numbers,"template terminals")
            sc = align(wires,numbers,r["nets"],pins,peer["rotation"],.01)
            board = align(tracks,numbers,r["nets"],pads,template["rotation"],.2)
            need(len(sc)==len(board)==1,"ambiguous or missing site for "+ref)
            alternatives.append((sc.pop(), board.pop(),template["layer"],peer["designator"]))
        need(alternatives and len({x[:3] for x in alternatives})==1,"no consistent peer")
        s,b,layer,source = min(alternatives)
        plan.append(dict(**r,peer=source,schematic=list(s),pcb=list(b),layer=layer))
    for side in ("schematic","pcb"):
        need(len({tuple(p[side][:2]) for p in plan})==len(plan),"overlapping sites")
    return plan
