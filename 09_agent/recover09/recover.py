"""Blind CAD review and transactional recovery. No archive or fixture identifiers."""
from pathlib import Path
from collections import defaultdict,Counter
import math
import sys
import re

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"power09"))
from power import (features,models,check,number,rail,pack,read,digest,serial,parse_pair,
                   electrical_data,connectivity,coupled,transient)
from intent import structural,apply,library,persist
from engine import dangling,encode
from residual import holes,insert,xy,pose,geometry


def load_envelope(info):
    """Bounded simultaneous switching estimates, not measured operating currents."""
    caps=defaultdict(dict)
    consumers=defaultdict(dict)
    bias=defaultdict(float)
    for r,x in info.items():
        for net in set(x["nodes"]):
            v=rail(net)
            if not v:
                continue
            if x["kind"]=="C" and "GND" in x["nodes"]:
                caps[net][r]=number(x["value"])
            elif x["kind"]=="R":
                bias[net]+=1000*v/number(x["value"])
            elif r.startswith(("U","IC","LED")) and "GND" in x["nodes"]:
                consumers[net][r]=(2,30) if "WS281" in x["device"] else (1,12)
    result={}
    for n,values in caps.items():
        loads=consumers[n]
        low=max(1,sum(a for a,b in loads.values()))
        high=min(500,max(low,math.ceil(sum(b for a,b in loads.values())+bias[n])))
        if low>500:
            continue
        def solve(m,ns,skip=None):
            return transient(tuple(sorted(v for r,v in values.items() if r!=skip)),m,ns)
        result[n]=dict(consumers=len(loads),biasLimitmA=round(bias[n],4),mA=[low,high],
            excursionmV=[solve(low,100),solve(high,800)],
            withoutmV={r:solve(high,800,r) for r in values})
    return result


def channel(x):
    nets=x["nodes"]
    if len(nets)!=2 or x["kind"] not in ("R","C"):
        return None
    def family(n):
        if rail(n) is not None:
            return n
        if re.fullmatch(r"N\$\d+",n):
            return "anonymous"
        if re.fullmatch(r"[A-Za-z_]+[0-9]+",n):
            return re.sub(r"\d+$","#",n)
        return n
    return x["kind"],x["device"],x["pkg"],tuple(sorted(map(family,nets)))


def electrical(info,sim):
    edits={}
    reasons={}
    groups=defaultdict(list)
    for ref,x in info.items():
        if not x["kind"]:
            continue
        expected=library(x)
        if expected and not math.isclose(number(expected),number(x["value"]),rel_tol=1e-6):
            edits["common:"+ref]=("both",ref,expected)
            reasons[ref]="library"
        if channel(x) and not expected:
            groups[channel(x)].append(ref)
        if x["kind"]=="R" and set(x["nodes"])&set(sim["weak"]):
            edits.setdefault("common:"+ref,None)
    for (kind,dev,pkg,nets),group in groups.items():
        label,count=Counter(info[r]["value"] for r in group).most_common(1)[0]
        if count<3 or count*3<len(group)*2:
            continue
        for r in group:
            v=number(info[r]["value"])
            nominal=number(label)
            if .1<v/nominal<10:
                continue
            repeated=any("#" in n for n in nets)
            # Only repair gross series/bias deviations in repeated numbered channels.
            # Same-rail capacitors can serve different functions, even within a bank.
            if kind=="R" and repeated and count>=4:
                edits["common:"+r]=("both",r,label)
                reasons[r]="numbered peers"
            else:
                edits["common:"+r]=None
                reasons[r]="unconfirmed outlier"
    return edits,reasons


def loose(doc):
    return bool(dangling(doc)) or any(s.find("wire") is not None and s.find("pinref") is None
        for s in doc["sch"].findall(".//nets/net/segment"))


def verify_geometry(saved,targets):
    # Independently re-read library transforms and net identity at every rebuilt contact.
    doc=electrical_data(parse_pair(saved))
    a,b,nets,wanted,actual,_=connectivity(doc)
    for r in targets:
        inst,=[s for s in doc["sch"].findall(".//instances/instance") if s.get("part")==r]
        links=geometry(doc,a[r],inst,b[r])
        check(len(links)==2,"missing library pins")
        for pin,pad,ds,dt in links:
            name=wanted[r,pad]
            check([n for n,_ in actual[r,pad]]==[name],"contact drift")
            seg,=[s for n in doc["sch"].findall(".//nets/net") if n.get("name")==name
                  for s in n.findall("segment") if any(x.get("pin")==pin and x.get("part")==r
                                                        for x in s.findall("pinref"))]
            for subject,pos in ((seg,pose(ds,inst,xy(inst))),(nets[name],pose(dt,b[r],xy(b[r])))):
                check(any(math.dist(pos,(float(w.get("x"+k)),float(w.get("y"+k))))<.0002
                          for w in subject.findall("wire") for k in "12"),"wire mismatch")


def audit(data,cards):
    raw=parse_pair(data)
    doc=electrical_data(raw)
    found={}
    base=structural(doc)
    report=dict(findings=found,written=False,releaseReady=False)
    if base:
        found.update(base)
        if not all(base.values()):
            return report,None
        apply(doc,base)
        check(not structural(doc),"incomplete structural fix")
    candidates=holes(doc)
    if candidates:
        insert(doc,candidates)
        found.update({"lost:"+r:("rebuild",r) for r in candidates})
        report["reconstructed"]=sorted(candidates)
        check(not structural(doc),"reconstructed connectivity")
    if loose(doc):
        found["unresolved-wire"]=None
    info=features(doc)
    sim=coupled(info,cards)
    report.update(simulation=sim,loads=load_envelope(info),connected=len(info))
    changes,why=electrical(info,sim)
    found.update(changes)
    report["basis"]=why
    if not found or not all(found.values()):
        return report,None
    if changes:
        apply(doc,changes)
    after=encode(doc,raw)
    if not (changes or candidates):
        after["sch"]=data["sch"]
    return report,after


def review(data,cards,dest=None):
    report,after=audit(data,cards)
    if after is None or dest is None:
        return report
    def accepted(saved):
        verify_geometry(saved,report.get("reconstructed",[]))
        post,_=audit(saved,cards)
        report["residual"]=sorted(post["findings"])
        return not post["findings"] and not post["simulation"]["weak"]
    if accepted(after):
        persist(dest,after,accepted)
        report["written"]=True
    return report


if __name__=="__main__":
    import argparse
    p=argparse.ArgumentParser()
    for arg in ("sch","brd","models"):
        p.add_argument(arg,type=Path)
    p.add_argument("--repair-copy",type=Path)
    a=p.parse_args()
    data=dict(sch=a.sch.read_bytes(),brd=a.brd.read_bytes())
    print(pack(review(data,models(a.models),a.repair_copy)).decode())
