"""Post-score experiment only. Infer a voltage divider from explicit signal net labels."""
import argparse
from collections import defaultdict
from math import isclose
from pathlib import Path
import json
import re

import parameter
from limit_inputs import analyze, read
from rated_guard import rated
from role_spice import old


def label(net):
    m=re.fullmatch(r"([A-Z][A-Z0-9_]*)_([1-9]\d?)V(\d{0,2})",net.upper())
    if m:
        return m[1],float(m[2]+"."+m[3])


def dividers(facts,parts):
    """Require a named receiver pin, a ground leg and no other shunt on the tap."""
    taps=defaultdict(list)
    for ref,p in parts.items():
        for n,_ in p["pads"].values():
            taps[n].append(ref)
    for tap,refs in sorted(taps.items()):
        lv=label(tap)
        if not lv or len(set(refs))!=2 or len(refs)!=2:
            continue
        pins=[pin for _,_,bank in facts["devices"] for pin,n in bank if n==tap]
        if len(pins)!=1 or not re.match(r"^(?:U?RXD?|DIN|SDI|INPUT)\d*$",pins[0].upper()):
            continue
        pair={}
        for ref in refs:
            p=parts[ref]
            if p["kind"]!="R" or p["ambiguous"] or any(not n or ns!=[n] for n,ns in p["pads"].values()):
                break
            other,=[n for n,_ in p["pads"].values() if n!=tap]
            high=label(other)
            if other.upper() in ("GND","0","DGND"):
                pair["bottom"]=ref
            elif high and high[0]==lv[0] and high[1]>lv[1]:
                pair.update(top=ref,railV=high[1])
        if "top" in pair and "bottom" in pair:
            yield dict(pair,outputV=lv[1])


def masked(parts,divider,ref,tolerance=.05):
    """The value, device name, package and library of ref are never consulted."""
    if not 0<tolerance<1 or ref not in (divider["top"],divider["bottom"]):
        raise ValueError("invalid constraint")
    top=ref==divider["top"]
    peer=parts[divider["bottom" if top else "top"]]
    q=rated(peer["sch"],"R")
    if not q or q!=rated(peer["pcb"],"R") or q[0]<=0 or q[2]=="interleaved":
        return None
    v=divider["outputV"]
    c=dict(mode="divider",upperTarget=top,peerOhm=float(q[0]),railV=divider["railV"],
           tapRangeV=[v*(1-tolerance),v*(1+tolerance)])
    bounds=parameter.intersection([parameter.inverse(c)])
    if not bounds["satisfiable"]:
        return None
    # E12, 1 ohm through 8.2 megohms. Include neighbors as negative controls.
    grid=[x*10.**d for d in range(-1,6) for x in (10,12,15,18,22,27,33,39,47,56,68,82)]
    good=[i for i,x in enumerate(grid) if parameter.fits(x,bounds)]
    if not good:
        return None
    return dict(condition=c,bounds=bounds,grid=grid[max(good[0]-1,0):good[-1]+2])


def measure(plan,cache):
    c,grid=plan["condition"],plan["grid"]
    deck,rows=old._deck(c,grid)
    batch=dict(runs=0,cacheHits=0)
    trace={}
    raw=old.sc._measure(cache,deck,["tap_v"+str(i) for i in range(len(rows))],batch,trace)
    measurements=[]
    lo,hi=c["tapRangeV"]
    for i,(x,row) in enumerate(zip(grid,rows,strict=True)):
        v=raw["tap_v"+str(i)]
        if not isclose(v,row["analytic"]["tap_v"],rel_tol=.001) or (lo<=v<=hi)!=parameter.fits(x,plan["bounds"]):
            raise ValueError("solver disagreement")
        measurements.append(dict(ohm=x,volts=v,consistent=lo<=v<=hi))
    possible=[m["ohm"] for m in measurements if m["consistent"]]
    return dict(condition=c,bounds=plan["bounds"],measured=measurements,deck=trace["deck"],
                backend=batch["simulator"],unique=possible[0] if len(possible)==1 else None,
                humanReview=True)


def sweep(sources,cache):
    proposals=[]
    for folder in sorted(sources.glob("p[0-9][0-9]")):
        facts,parts,_=analyze(read(folder))
        for divider in dividers(facts,parts):
            for ref in (divider["top"],divider["bottom"]):
                plan=masked(parts,divider,ref)
                if plan:
                    proposals.append(dict(board=folder.name,ref=ref,**measure(plan,cache)))
    for row in proposals:
        _,parts,_=analyze(read(sources/row["board"]))
        ref=row["ref"]
        nominal=rated(parts[ref]["sch"],"R")
        row["matches"]=None if row["unique"] is None or not nominal else nominal[0]==row["unique"]
    return dict(stage="post-score only",assumptions="ideal high-impedance input, nominal output +/-5%, E12",rows=proposals)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("sources",type=Path)
    cli.add_argument("cache",type=Path)
    cli.add_argument("output",type=Path)
    args=cli.parse_args()
    result=sweep(args.sources,args.cache)
    with args.output.open("x",encoding="utf8") as f:
        print(json.dumps(result,indent=2,allow_nan=False),file=f)
