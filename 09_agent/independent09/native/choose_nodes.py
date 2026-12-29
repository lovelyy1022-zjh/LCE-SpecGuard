"""Deterministic injection. Kept out of the worker import graph."""
from collections import Counter,defaultdict
from hashlib import sha256


def choose(desc,seed):
    """Detach one pin on a separate network and two pins sharing a signal.

    One of the two shared pins is moved onto an unrelated third network.
    The choice depends on source digest, not subsequent repair or diagnostic output.
    """
    state=desc["state"]
    board=state["pcb"]
    def rank(key):
        return sha256((seed+"|"+str(key)).encode()).digest()
    rows=defaultdict(list)
    for p in state["sch"]["netlist"]["rows"]:
        rows[p["designator"]].append(p)
    attrs=defaultdict(list)
    for x in state["attrs"]:
        attrs[x["designator"]].append(x.get("uniqueId"))
    count=Counter(x["designator"] for x in board["components"])
    nets=set(board["netNames"])-{None,""}
    links=defaultdict(set)
    for part in board["components"]:
        ref=part["designator"]
        records=rows[ref]
        if not ref or count[ref]!=1 or ref in desc["locked"] or len(attrs[ref])!=1:
            continue
        uid=attrs[ref][0]
        if not uid or not all(t["uniqueId"]==uid for t in records):
            continue
        logical={str(t["pinNumber"]):t["net"] for t in records}
        physical={str(t["padNumber"]):t.get("net") for t in part["pads"]}
        if len(physical)!=len(part["pads"]) or len(logical)!=len(records):
            continue
        connected=[(pin,n) for pin,n in logical.items() if n in nets and physical.get(pin)==n]
        if len(connected)<2 or any(n and n!=physical.get(pin) for pin,n in logical.items()):
            continue
        for pin,n in connected:
            links[n].add((ref,pin))
    for n in sorted(links,key=rank):
        if len(links[n])<3:
            continue
        a,b=next(((x,y) for x in sorted(links[n],key=rank)
                  for y in sorted(links[n],key=rank) if x[0]!=y[0]),(None,None))
        if a is None:
            continue
        for m in sorted(links.keys()-{n},key=rank):
            if len(links[m])<2:
                continue
            for c in sorted(links[m],key=rank):
                if c[0] in {a[0],b[0]}:
                    continue
                wrong=sorted(links.keys()-{n,m},key=rank)
                if wrong:
                    return [(*a,n,wrong[0]),(*b,n,""),(*c,m,"")]
    raise ValueError("no eligible independent and shared networks")
