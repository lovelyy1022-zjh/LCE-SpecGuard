"""Corroborate unsupported stubs and electrical outliers before classifying a board."""
import argparse
from collections import defaultdict
import math
from pathlib import Path
import re
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"equiv09"))
from guard import (scan, parse_pair, electrical_data, features, models, assemble, apply, insert,
                   encode, persist, pack, check, residuals, number, library, connectivity, hypotheses)
from slots import vacant
from modules import rail, compare
from engine import dangling
from residual import point
from eagle_spice import quantity


def on_segment(pos,w):
    a,b=[point(float(w.get("x"+k)),float(w.get("y"+k))) for k in "12"]
    if pos in (a,b) or w.get("curve"):
        return False
    return math.isclose(math.dist(a,pos)+math.dist(pos,b),math.dist(a,b),abs_tol=1e-6)


def wire_reasons(doc, slots):
    if any(s.get("brd") is not None for s in slots):
        return ["paired residual geometry"]
    open_ends,_,_=vacant(doc)
    orphan=set()
    for pos,entries in open_ends.items():
        for net,seg in entries:
            if any(on_segment(pos,w) for w in seg.findall("wire")):
                continue
            if seg.find("label") is None:
                orphan.add(net)
            if seg.find("pinref") is None and seg.find("label") is None:
                return ["unowned schematic segment"]
    if set(dangling(doc)) & orphan:
        return ["isolated supply symbol"]
    if any(set(s["nets"]) <= orphan for s in slots):
        return ["vacant symbol span"]
    if len(orphan)>=2 and any(rail(n) is not None for n in orphan):
        return ["free supply and second net"]
    if orphan:
        for sig in doc["brd"].findall(".//signals/signal"):
            if (sig.get("name") in orphan and sig.find("wire") is not None and
                    len(sig.findall("contactref")) < 2):
                return ["matching unsupported branch"]
    return []


def part_number_groups(doc, info):
    """Same explicit product code and package, not just nearby passives."""
    groups=defaultdict(list)
    for elem in doc["brd"].findall(".//elements/element"):
        ref=elem.get("name")
        if ref not in info or not info[ref]["kind"]:
            continue
        codes={x.get("value","").strip() for x in elem.findall("attribute")
               if x.get("name","").upper() in ("PROD_ID","MPN","LCSC","MANUFACTURER_PART_NUMBER")}
        codes={c for c in codes if len(c)>=4 and re.search(r"\d",c)}
        if len(codes)==1:
            groups[info[ref]["kind"],elem.get("package"),next(iter(codes))].append(ref)
    return list(groups.values())


def consensus(doc, info):
    for group in part_number_groups(doc, info):
        if len(group)<3:
            continue
        values=defaultdict(list)
        for ref in group:
            values[number(info[ref]["value"])].append(ref)
        if len(values)!=2:
            continue
        common,other=sorted(values,key=lambda x:len(values[x]),reverse=True)
        if len(values[other])==1:
            r=values[other][0]
            if not library(info[r]):
                yield r,info[values[common][0]]["value"],sorted(values[common])


def charge_flags(info):
    # A 5 mA, 100 ns local step and 100 mV budget require 5 nF.
    # Require a connected load and larger parallel storage, then simulate this local branch.
    for ref,x in info.items():
        if x["kind"]!="C" or "GND" not in x["nodes"] or library(x):
            continue
        supply=next((n for n in x["nodes"] if rail(n)), None)
        if not supply or number(x["value"]) >= .005*100e-9/.1:
            continue
        if not any(r.startswith(("IC","U")) and {supply,"GND"}<=set(y["nodes"]) for r,y in info.items()):
            continue
        if not any(y["kind"]=="C" and set(y["nodes"])=={supply,"GND"} and
                   number(y["value"])>=1e-6 for y in info.values()):
            continue
        test=compare("C", x["nodes"], {}, [x["value"]])
        if any(t["value"]==number(x["value"]) and not t["passed"] for t in test["trials"]):
            yield ref


def classify(doc,state):
    issues=dict(state["issues"])
    repairs=dict(state["repairs"])
    advisory={}
    evidence={}
    if state["phase"]!="electrical":
        return issues,repairs,advisory,evidence
    info=features(doc)
    if "unresolved-wire" in issues:
        proof=wire_reasons(doc,state["slots"])
        if proof:
            evidence["unresolved-wire"]=proof
        else:
            issues.pop("unresolved-wire")
            advisory["wire"]="uncorroborated endpoint or non-net copper"
    for r,t in state.get("suspects",{}).items():
        x=info[r]
        key="common:"+r
        # A resistor beside an LED may instead drive another load. The generic
        # direct LED fixture is inapplicable unless a rail terminates this part.
        explicit=library(x)
        if key not in repairs and (explicit and quantity(explicit) and
                math.isclose(number(explicit),number(x["value"])) or
                t["role"]=="indicator" and not any(rail(n) for n in x["nodes"])):
            if key in issues and not set(x["nodes"]).intersection(state["simulation"]["weak"]):
                issues.pop(key)
                advisory[key]="generic stimulus unsupported by device or topology"
    for r,val,peers in consensus(doc,info):
        key="common:"+r
        issues[key]=repairs[key]=("both",r,val)
        evidence[key]=["matching product and package",*peers]
    for r in charge_flags(info):
        key="common:"+r
        issues.setdefault(key,None)
        evidence.setdefault(key,["low local charge reserve under probe", "review required"])
    return issues,repairs,advisory,evidence


def review(data,cards,dest=None,limit=8):
    check(0<=limit<=16,"iteration cap")
    current=data
    findings,steps,rebuilt={},[],[]
    out=dict(findings=findings,steps=steps,reconstructed=rebuilt,slots=[],planes=[],
             provisional=[],causes=[],advisory={},written=False,releaseReady=False)
    for step in range(limit+1):
        raw=parse_pair(current)
        doc=electrical_data(raw)
        state=scan(doc,cards)
        if "simulation" in state and "simulation" not in out:
            out.update(simulation=state["simulation"],connected=state["connected"])
        issues,changes,notes,proof=classify(doc,state)
        out["advisory"].update(notes)
        slots=state.get("slots",[])
        if slots:
            out["slots"]=slots
        if len(slots)==1 and (not changes or state["phase"]=="placement"):
            slot=slots[0]
            if slot["brd"] is None:
                out["planes"]=hypotheses(doc,features(doc),slot)
            elif set(issues)=={"unresolved-wire"} or slot.get("proposal"):
                candidate=assemble(doc,slot)
                if candidate:
                    ref,nodes=candidate
                    out["provisional"].append(ref)
                    issues=changes={"provisional:"+ref:("insert",ref)}
                    state["candidates"]={ref:nodes}
        # Keep each causal stage. Revisit the electrical network after each edit
        # so an open or swapped pad cannot conceal a second, shared defect.
        if issues:
            out["causes"].append(dict(phase=state["phase"],sites=sorted(issues),support=proof))
        findings.update(issues)
        out["residual"]=sorted(issues)
        if not issues:
            break
        if not changes or step==limit:
            out["stop"]="limit" if step==limit else "manual review"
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
        current2=encode(doc,raw)
        if op[0] not in ("both","insert"):
            current2["sch"]=current["sch"]
        current=current2
    if not steps:
        return out
    def accept(saved):
        out["residual"]=residuals(saved,cards,rebuilt)
        reloaded=electrical_data(parse_pair(saved))
        again=classify(reloaded,scan(reloaded,cards))[0]
        out["residual"].extend(sorted(again))
        return not out["residual"]
    if dest is not None and accept(current):
        persist(dest,current,accept)
        out["written"]=True
    return out


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for k in ("sch","brd","models"):
        parser.add_argument(k,type=Path)
    parser.add_argument("--repair-copy",type=Path)
    a=parser.parse_args()
    print(pack(review(dict(sch=a.sch.read_bytes(),brd=a.brd.read_bytes()),models(a.models),a.repair_copy)).decode())
