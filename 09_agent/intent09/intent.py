"""Infer editable sites without the original project or test labels."""
from collections import Counter,defaultdict
import re
import tempfile
from cosim import refs,cosim,connectivity,check,number,rail,pack,serial,parse_pair
from eagle_spice import change_contact,gaps,read_pair


def structural(doc):
    parts,elements,nets,wanted,actual,pins=connectivity(doc)
    findings={}
    def add(kind,site,repair=None):
        key=kind+":"+site
        check(key not in findings,"ambiguous site")
        findings[key]=repair
    refs={r for r,_ in wanted}
    for ref in sorted(refs):
        if ref not in elements:
            add("missing",ref)
        else:
            val=parts[ref].get("value")
            if val and elements[ref].get("value")!=val:
                add("value",ref,("value",ref,val))
    drift=defaultdict(list)
    for (r,pad),name in wanted.items():
        if r not in elements:
            continue
        entries=actual[r,pad]
        now={k for k,c in entries}
        if now=={name}:
            continue
        if not entries:
            add("open",r+"."+pad,("contact",r,pad,name))
        elif len(entries)==1:
            drift[r].append((pad,entries[0][0],name))
        else:
            add("conflict",r+"."+pad)
    for r,entries in drift.items():
        if len(entries)==2 and entries[0][1:]==entries[1][1:][::-1]:
            add("swap",r,("swap",r,entries))
        else:
            for pad,old,new in entries:
                add("net",r+"."+pad,("contact",r,pad,new))
    for k in actual.keys()-wanted.keys():
        add("extra",".".join(k))
    for name,node in nets.items():
        matches=list(gaps(node))
        if len(matches)==1:
            w,u,a,d=matches[0]
            add("gap",name,("join",name,a,d))
        elif matches:
            add("multiple gaps",name)
    return findings


def apply(doc,findings):
    parts,elements,nets,wanted,actual,pins=connectivity(doc)
    for op in findings.values():
        kind,r,*args=op
        if kind=="both":
            parts[r].set("value",args[0])
            elements[r].set("value",args[0])
        elif kind=="value":
            elements[r].set("value",args[0])
        elif kind=="contact":
            change_contact(nets,actual,r,*args)
        elif kind=="swap":
            for pad,old,new in args[0]:
                change_contact(nets,actual,r,pad,new)
        elif kind=="join":
            (w,u,a,d),=gaps(nets[r])
            for suffix,pt in zip(("1","2"),(a,d)):
                for axis,val in zip("xy",pt):
                    w.set(axis+suffix,str(val))
            nets[r].remove(u)
        else:
            raise ValueError("unsafe operation")


def stock(info):
    counts=Counter((x["kind"],x["pkg"],x["value"]) for x in info.values() if x["kind"])
    return [[*key,n] for key,n in sorted(counts.items())]


def inventory_delta(info,inventory):
    """Allocate a deficit only when every eligible site requires the same value."""
    expected=Counter()
    current=defaultdict(list)
    for kind,pkg,label,n in inventory:
        check(kind in ("R","C") and number(label) and type(n)==int and n>0,"bad stock")
        expected[kind,pkg,label]+=n
    for r,x in info.items():
        if x["kind"]:
            current[x["kind"],x["pkg"],x["value"]].append(r)
    have=Counter({key:len(v) for key,v in current.items()})
    for kind,pkg in sorted({key[:2] for key in have.keys()|expected.keys()}):
        def group(c):
            return {k:v for k,v in c.items() if k[:2]==(kind,pkg)}
        excess=group(have-expected)
        deficit=group(expected-have)
        if not excess and not deficit:
            continue
        if sum(excess.values())!=sum(deficit.values()):
            yield "stock:"+kind+"/"+pkg,None
            continue
        for k,n in excess.items():
            if len(current[k])!=n:
                yield "stock:"+kind+"/"+pkg,None
                continue
            for r in current[k]:
                yield "common:"+r,("both",r,next(iter(deficit))[2]) if len(deficit)==1 else None


def library(x):
    s=x["device"]
    if x["kind"]=="R" and re.fullmatch(r"\d+(?:\.\d+)?K?OHM",s):
        return s[:-3].lower()
    if x["kind"]=="C" and re.fullmatch(r"\d+(?:\.\d+)?[UNP]F",s):
        return s[:-1].lower()+"F"


def infer(info,simulation,inventory=None):
    alerts={}
    evidence={}
    peers=defaultdict(list)
    for r,x in info.items():
        if not x["kind"]:
            continue
        v=library(x)
        if v and not abs(number(v)/number(x["value"])-1)<1e-6:
            alerts["common:"+r]=("both",r,v)
            evidence[r]="library"
        if x["kind"]=="R":
            if set(x["nodes"]) & set(simulation["weak"]):
                alerts.setdefault("common:"+r,None)
                evidence.setdefault(r,"interface thresholds")
            if len(x["nodes"])==2:
                a,b=sorted(x["nodes"],key=lambda n:rail(n) is None)
                if rail(a) is not None and rail(b) is None:
                    # Do not conflate LED current limits with digital bias networks.
                    if not any(y["value"] in ("RED","GREEN") and b in y["nodes"] for y in info.values()):
                        peers[x["pkg"],a].append(r)
    for group in peers.values():
        hist=Counter(info[r]["value"] for r in group)
        mode,n=hist.most_common(1)[0]
        if n>=2 and n==len(group)-1:
            for r in group:
                if number(info[r]["value"])!=number(mode) and not library(info[r]):
                    alerts["common:"+r]=("both",r,mode)
                    evidence[r]="same-rail bias consensus"
    if inventory is not None:
        # A complete external inventory vetoes guesses inconsistent with its counts.
        confirmed=dict(inventory_delta(info,inventory))
        for k,cmd in confirmed.items():
            if cmd:
                if k in alerts and alerts[k] and number(cmd[2])!=number(alerts[k][2]):
                    confirmed[k]=None
                else:
                    evidence[cmd[1]]="anonymous inventory"
        for k,cmd in alerts.items():
            if k not in confirmed:
                confirmed[k]=None
        alerts=confirmed
    return alerts,evidence


def analyze(data,cards,inventory=None):
    doc=parse_pair(data)
    issues=structural(doc)
    if issues:
        return dict(findings=issues,stage="CAD")
    info=refs(doc)
    sim=cosim(info,cards)
    issues,reasons=infer(info,sim,inventory)
    if sim["weak"] and not issues:
        issues["unresolved interface"]=None
    return dict(findings=issues,evidence=reasons,stage="intent",simulation=sim,connected=len(info))


def persist(dest,data,verify):
    check(not dest.exists(),"output exists")
    with tempfile.TemporaryDirectory(dir=dest.parent) as d:
        temp=type(dest)(d)/"pair"
        temp.mkdir()
        for k in ("sch","brd"):
            (temp/("project."+k)).write_bytes(data[k])
        check(read_pair(temp)==data and verify(read_pair(temp)),"copy rejected")
        temp.rename(dest)


def repair(data,dest,cards,inventory=None):
    report=analyze(data,cards,inventory)
    ops=report["findings"]
    report["written"]=False
    if ops and all(ops.values()):
        doc=parse_pair(data)
        apply(doc,ops)
        revised=serial(doc)
        if not any(op[0]=="both" for op in ops.values()):
            revised["sch"]=data["sch"]
        def passes(candidate):
            result=analyze(candidate,cards,inventory)
            report["residual"]=sorted(result["findings"])
            return not report["residual"]
        if passes(revised):
            persist(dest,revised,passes)
            report["written"]=True
    return report
