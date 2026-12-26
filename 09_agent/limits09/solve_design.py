"""Read-only EAGLE pair inspection with optional, explicitly supplied design limits."""
import argparse
import json
from math import isfinite
from pathlib import Path
import parameter
import after_check
from limit_inputs import analyze
from rated_guard import rated
from reaudit import inspect_input, verify_delta
from role_spice import old

GOALS={"tapRangeV":("divider",), "bandHz":("lowpass","highpass","rc_resistor"),
       "requiredHoldS":("hold_current","hold_resistor")}


def _positive(v):
    return type(v) in (float,int) and 0<v<=1e15 and isfinite(v)


def interval(facts,parts,ref,goal):
    """Target voltage, hold time and frequency have to come from an actual design requirement."""
    if type(goal) is not dict or len(goal)!=1 or next(iter(goal)) not in GOALS:
        raise ValueError("specify exactly one supported physical requirement per target")
    name,v=next(iter(goal.items()))
    if name=="requiredHoldS":
        if not _positive(v):
            raise ValueError("positive hold time in seconds required")
    elif type(v) is not list or len(v)!=2 or not all(map(_positive,v)) or v[0]>v[1]:
        raise ValueError("invalid physical interval")
    p=parts[ref]
    if p["ambiguous"] or any(not net or rows!=[net] for net,rows in p["pads"].values()):
        raise ValueError("resolve target connectivity first")
    other={r:x for r,x in parts.items() if r!=ref}
    masked=dict(p,sch="",pcb="",library="")
    windows=[]
    for role in ("diagnostic","divider","filter","coupling","bulk","decoupling"):
        c=old._condition(facts,other,ref,masked,role)
        if c and c["mode"] in GOALS[name]:
            w=parameter.inverse(dict(c,**goal))
            if w and w not in windows:
                windows.append(w)
    if len(windows)!=1:
        raise ValueError("missing or ambiguous operating topology for "+ref)
    base=parameter.profile(facts,other,ref,masked)
    window=parameter.intersection(windows+[(base["min"],base["max"],base["target"],"network")])
    window["modes"]=sorted(set(base["modes"]+[windows[0][3]]))
    return window


def inspect(data,goals,baseline=None):
    facts,parts,_=analyze(data)
    if type(goals) is not dict or set(goals)-set(parts):
        raise ValueError("unknown target")
    bounds={}
    for ref,p in sorted(parts.items()):
        w=interval(facts,parts,ref,goals[ref]) if ref in goals else parameter.profile(facts,parts,ref,p)
        nominal=rated(p["sch"],ref[0])
        supported=(nominal and nominal==rated(p["pcb"],ref[0]) and not p["ambiguous"] and
                   all(net and rows==[net] for net,rows in p["pads"].values()))
        state="unconstrained"
        if w["modes"]:
            if not w["satisfiable"]:
                state="conflicting limits"
            elif not supported:
                state="unresolved"
            elif nominal[2]=="interleaved":
                state="review marking"
            else:
                state="within limits" if parameter.fits(nominal[0],w) else "outside limits"
        bounds[ref]=dict(w,state=state,unit="ohm" if ref[0]=="R" else "pF")
    prior=analyze(baseline)[1] if baseline else parts
    extra=dict(stage="development only",
               looseEnds=after_check.loose.inspect(data),
               asymmetricChannels=list(after_check.mirrored(facts,parts)),
               copiedSeries=sorted(after_check.series_copy(prior,parts)))
    return dict(bounds=bounds,review=inspect_input(data,{}),additionalChecks=extra,
                requiresHumanApproval=True)


def pair(folder):
    result={}
    for ext in ("sch","brd"):
        path=folder/("board."+ext)
        if path.stat().st_size>32*1024**2:
            raise ValueError("oversize design")
        raw=path.read_bytes()
        if b"<!ENTITY" in raw.upper() or b"\0" in raw:
            raise ValueError("only plain EAGLE XML supported")
        result[ext]=raw
    return result


def unique(items):
    if len(items)!=len(dict(items)):
        raise ValueError("duplicate setting")
    return dict(items)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder",type=Path)
    cli.add_argument("--requirements",type=Path)
    cli.add_argument("--candidate",type=Path)
    cli.add_argument("--edit",action="append",default=[])
    cli.add_argument("--output",type=Path)
    args=cli.parse_args()
    if bool(args.candidate)!=bool(args.edit):
        cli.error("candidate and explicit edit list required together")
    goals=json.loads(args.requirements.read_bytes(),object_pairs_hook=unique) if args.requirements else {}
    before=pair(args.folder)
    result=dict(input=inspect(before,goals))
    if args.candidate:
        after=pair(args.candidate)
        result.update(candidate=inspect(after,goals,before),deltaAlerts=verify_delta(before,after,args.edit))
    text=json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2)
    if args.output:
        with args.output.open("x",encoding="utf8") as f:
            f.write(text+"\n")
    else:
        print(text)
