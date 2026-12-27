"""Independent leave-one-out audit over untouched R/C devices. No project or trial labels."""
from collections import defaultdict
import math
import re

from single_inputs import analyze
import device_limits as dl
from circuit_pair import channels
from cycle import ref


def rail(n):
    return bool(dl.ground(n) or dl.power(n) or n.upper() in {"VDD","VCC","VBUS","VIN"})


def footprints(parts):
    """All signal-connected passive neighbors, including indirect feedback paths."""
    neighbors=defaultdict(set)
    for name,p in parts.items():
        for net in dl.wires(p):
            if net and not rail(net):
                neighbors[net].add(name)
    reach={}
    for name in parts:
        if name in reach:
            continue
        group=set()
        todo=[name]
        while todo:
            r=todo.pop()
            if r in group:
                continue
            group.add(r)
            for n in dl.wires(parts[r]):
                todo.extend(neighbors.get(n,set())-group)
        for member in group:
            reach[member]=group
    return reach


def masked_view(devices,parts,r):
    """Hold out both value fields, library description and all target metadata."""
    old=parts[r]
    target={k:old[k] for k in ("kind","pads","ambiguous","pkg")}
    target.update(sch="",pcb="",library="")
    peers=dict(parts)
    peers[r]=target
    nets=dl.wires(target)
    suggestions=sorted({round(q,10) for _,q,_ in channels({"devices":devices},peers,r,target)
                        if q>0 and math.isfinite(q)})
    # A resistor coupling reset inputs needs a verified drive and timing budget.
    # Large series impedance is a review trigger, never an inferred nominal.
    reset={n for _,_,pins in devices for pin,n in pins if n in nets and
           re.fullmatch(r"(?:N?RESET|RST)(?:_N|B)?",pin.upper().strip("!/~#"))}
    reset_path=bool(old["kind"]=="R" and len(reset)==2 and not any(rail(n) for n in nets))
    polarized=bool(old["kind"]=="C" and set(target["pads"])=={"+","-"})
    return suggestions,reset_path,polarized


def severe(q,w):
    region=w.get("interval") or ()
    center=w.get("estimate")
    if not (q and center and center>0 and w.get("valid") and len(region)==2):
        return False
    lo,hi=region
    return bool(0<lo<=hi and (q*4<lo or q>4*hi) and max(q/center,center/q)>=10)


def evaluate(before,after,edits,proofs,wide):
    """Separate actual mismatch, engineering review, and lack of evidence."""
    original=analyze(before)[1]
    facts,parts,_=analyze(after)
    changed={ref(s) for s in edits}
    alerts=[]
    records=[]
    for r,p in sorted(parts.items()):
        if r in changed or original.get(r)!=p:
            continue
        w=wide.get(r,{})
        t=proofs.get(r,{})
        row=dict(ref=r,matched=False,validMask=bool(w.get("valid")),assessed=False,
                 proof=bool(t.get("unique")),blocked=False)
        records.append(row)
        if not dl.joined(p):
            row["result"]="connection unresolved"
            continue
        choices,reset,polar=masked_view(facts["devices"],parts,r)
        q=dl.value(p)
        if q is None:
            row["result"]="marking unresolved"
            continue
        row["assessed"]=True
        row["matched"]=bool(row["proof"] and t["q"]==q)
        reason=None
        if t.get("conflict") and t.get("unique"):
            reason="decoded nominal contradicts installed value"
        elif t.get("block") and t.get("reason") not in IDENTITY:
            reason="unsupported ordering or operating conflict"
        elif not row["matched"]:
            if reset and q>=100000:
                reason="high impedance reset link"
            elif polar and 0<q<1000000:
                reason="small polarized capacitor needs review"
            elif severe(q,w) and (w.get("suspect") or polar or
                    (len(choices)==1 and choices[0]!=q)):
                reason="extreme masked discrepancy"
        if reason:
            row.update(result=reason,blocked=True)
            alerts.append(dict(site="common:"+r,reason=reason,block=True))
        elif row["matched"]:
            row["result"]="confirmed"
        elif row["validMask"] or choices:
            row["result"]="estimate only"
        else:
            row["result"]="unconstrained"
    return dict(scanned=len(records),alerts=alerts,devices=records)


IDENTITY={"conflicting part identities","ordering code and package disagree","incompatible specifications",
          "selection conflicts with part identity","unverified physical identity"}


def isolate(before,after,edits,proofs,scan):
    """Only an unchanged, separate branch may retain an unresolved identity as a warning."""
    old=analyze(before)[1]
    parts=analyze(after)[1]
    reach=footprints(parts)
    touched={ref(s) for s in edits}
    blocked={ref(a["site"]) for a in scan["alerts"] if a["block"] and a["site"]}
    affected=set().union(*(reach.get(r,{r}) for r in touched))
    notes=[]
    for r,t in sorted(proofs.items()):
        if t["reason"] not in IDENTITY:
            continue
        p=parts.get(r)
        unrelated=bool(touched and p and r not in affected and old.get(r)==p and
                       dl.value(p) is not None and not (reach[r]&blocked) and
                       not t.get("conflict") and t["reason"]!="incompatible specifications")
        notes.append(dict(site="identity:"+r,cleared=unrelated,
                  reason="isolated unchanged identity" if unrelated else "identity intersects repair"))
    return notes
