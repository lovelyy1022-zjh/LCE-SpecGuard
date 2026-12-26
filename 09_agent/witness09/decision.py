"""Closed-loop review with generic proposals and a separate copy verifier."""
import argparse
from pathlib import Path
import tempfile
import math

from anchors import propose, recheck
from reason import (scan, classify, models, parse_pair, electrical_data, features, pack, apply,
                    insert, encode, residuals, check, assemble, number)
from inspector import inspect, nominal
from expanded import simulate
from bench import read_pair


def validate(damaged, saved, cards, rebuilt, generic):
    audit=inspect(damaged,saved,cards)
    if audit["blocks"]:
        return audit
    for ref in generic:
        if not recheck(saved,ref):
            audit["blocks"].append("unresolved reconstructed terminals:"+ref)
    # The older validator assumes an explicit schematic wire at each pin.
    # Direct pin contacts instead pass two independent transform checks.
    audit["blocks"].extend(residuals(saved,cards,[r for r in rebuilt if r not in generic]))
    doc=electrical_data(parse_pair(saved))
    sim=simulate(doc,cards)
    audit["blocks"].extend("supply or signal:"+n for n in sim["weak"])
    audit["blocks"].extend("outside simulation:"+r for r in generic if r not in sim["used"])
    audit["modelled"]=len(sim["used"])
    return audit


def publish(dest, data, saved, cards, rebuilt, generic, report):
    """Only promote a read-back verified pair. Failure leaves no public output."""
    check(not dest.exists() and not dest.is_symlink(),"fresh destination required")
    with tempfile.TemporaryDirectory(dir=dest.parent) as stage:
        tmp=Path(stage)/"pair"
        tmp.mkdir()
        for ext in ("sch","brd"):
            (tmp/("project."+ext)).write_bytes(saved[ext])
        reread=read_pair(tmp)
        check(reread==saved,"staging drift")
        audit=validate(data,reread,cards,rebuilt,generic)
        report["acceptance"]=audit
        if audit["blocks"] or audit["concerns"]:
            report["stop"]="independent review"
            return
        check(not dest.exists() and not dest.is_symlink(),"destination conflict")
        tmp.rename(dest)
        report["written"]=True


def qualified(info, issues, changes, proof):
    for ref,x in info.items():
        if x["kind"] not in ("R","C"):
            continue
        v=nominal(x["kind"],x["device"])
        if not v or math.isclose(v,number(x["value"]),rel_tol=1e-6):
            continue
        key="common:"+ref
        if key not in changes:
            label=f"{v:.10f}".rstrip("0").rstrip(".") if x["kind"]=="R" else (
                f"{v*1e9:.9f}".rstrip("0").rstrip(".")+"nF")
            if not math.isclose(number(label),v,rel_tol=1e-6,abs_tol=1e-18):
                continue
            proof[key]=["numeric library value with qualifier"]
            issues[key]=changes[key]=("both",ref,label)


def review(data,cards,dest=None,limit=8):
    check(0<=limit<=16,"iteration limit")
    current=data
    findings,steps,rebuilt,generic={},[],[],[]
    out=dict(findings=findings,steps=steps,reconstructed=rebuilt,generic=generic,
             provisional=[],causes=[],advisory={},written=False,releaseReady=False)
    for turn in range(limit+1):
        raw=parse_pair(current)
        doc=electrical_data(raw)
        state=scan(doc,cards)
        issues,changes,notes,proof=classify(doc,state)
        out["advisory"].update(notes)
        slots=state.get("slots",[])
        candidate=None
        if state["phase"]=="electrical":
            info=features(doc)
            if "simulation" not in out:
                out["simulation"]=simulate(doc,cards)
            qualified(info,issues,changes,proof)
        if len(slots)==1 and slots[0]["brd"] is not None and (not changes or state["phase"]=="placement"):
            if set(issues)=={"unresolved-wire"} or slots[0].get("proposal"):
                candidate=assemble(doc,slots[0])
        if state["phase"]=="electrical" and not changes and not candidate and not rebuilt:
            proposal,candidate=propose(doc,info)
            if proposal["possible"]:
                out["hypothesis"]=proposal
                if not candidate:
                    issues.setdefault("unresolved-wire",None)
            if candidate:
                generic.append(candidate[0])
        if candidate:
            ref,nodes=candidate
            out["provisional"].append(ref)
            key="provisional:"+ref
            # Consume the generic wire alert only. Preserve other causal stages.
            issues.pop("unresolved-wire",None)
            changes={key:("insert",ref)}
            if state["phase"]=="placement":
                issues={}
            issues.update(changes)
            state["candidates"]={ref:nodes}
            proof[key]=["two matching pad positions","two schematic terminals","local SPICE probe"]
        if issues:
            out["causes"].append(dict(phase=state["phase"],sites=sorted(issues),support=proof))
        findings.update(issues)
        out["residual"]=sorted(issues)
        if not issues:
            break
        if not changes or turn==limit:
            out["stop"]="limit" if turn==limit else "manual review"
            return out
        key=sorted(changes)[0]
        if key in steps:
            out["stop"]="cycle"
            return out
        steps.append(key)
        op=changes[key]
        if op[0]=="insert":
            insert(doc,{op[1]:state["candidates"][op[1]]})
            rebuilt.append(op[1])
        else:
            apply(doc,{key:op})
        updated=encode(doc,raw)
        if op[0] not in ("insert","both"):
            updated["sch"]=current["sch"]
        current=updated
    if steps and dest is not None:
        publish(dest,data,current,cards,rebuilt,generic,out)
    return out


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for k in ("sch","brd","models"):
        parser.add_argument(k,type=Path)
    parser.add_argument("--repair-copy",type=Path)
    args=parser.parse_args()
    pair={k:getattr(args,k).read_bytes() for k in ("sch","brd")}
    print(pack(review(pair,models(args.models),args.repair_copy)).decode())
