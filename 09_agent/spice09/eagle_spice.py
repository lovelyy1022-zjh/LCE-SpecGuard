"""Generic EAGLE contact reconciliation and supply-interface SPICE probes."""
import copy
from collections import Counter,defaultdict
from pathlib import Path
import math
import re
import tempfile
import xml.etree.ElementTree as ET
from simulator import simulate,bypass,translate,ok,check,digest,pack,read

RAIL=re.compile(r"(?:VCC|VDD|VSS|VIN|VBAT|VOUT|GND|HV|LV|[+]?[0-9]+(?:[.][0-9]+)?V)",re.I)


def parse_pair(data):
    check(all(len(v)<8_000_000 and b"<!ENTITY" not in v.upper() for v in data.values()),"unsafe XML")
    return {k:ET.fromstring(v) for k,v in data.items()}


def serial(doc):
    return {k:b'<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE eagle SYSTEM "eagle.dtd">\n'+
            ET.tostring(v,encoding="utf-8") for k,v in doc.items()}


def indexed(items,key="name"):
    result={p.get(key):p for p in items}
    check(len(result)==len(items),"duplicate identifier")
    return result


def connectivity(doc):
    s,b=doc["sch"],doc["brd"]
    parts=indexed(s.findall(".//parts/part"))
    elements=indexed(b.findall(".//elements/element"))
    lib={}
    for library in s.findall(".//schematic/libraries/library"):
        for ds in library.findall("./devicesets/deviceset"):
            for dev in ds.findall("./devices/device"):
                key=(library.get("name"),ds.get("name"),dev.get("name"))
                check(key not in lib,"ambiguous device")
                lib[key]=dev
    nets=indexed(b.findall(".//signals/signal"))
    wanted={}
    pins=defaultdict(dict)
    for n in s.findall(".//nets/net"):
        for pin in n.findall(".//pinref"):
            ref=pin.get("part")
            p=parts[ref]
            device=lib[p.get("library"),p.get("deviceset"),p.get("device")]
            if not device.get("package"):
                continue
            if ref in elements:
                check(elements[ref].get("package")==device.get("package"),"unsupported package drift")
            match,=[e for e in device.findall("./connects/connect") if
                    (e.get("pin"),e.get("gate"))==(pin.get("pin"),pin.get("gate"))]
            for pad in match.get("pad").split():
                key=(ref,pad)
                check(wanted.setdefault(key,n.get("name"))==n.get("name"),"conflicting nets")
            pins[ref][pin.get("pin")]=n.get("name")
    actual=defaultdict(list)
    for name,node in nets.items():
        for c in node.findall("contactref"):
            actual[c.get("element"),c.get("pad")].append((name,c))
    return parts,elements,nets,wanted,actual,pins


def quantity(s):
    m=re.fullmatch(r"(\d+(?:\.\d+)?)([pnuµkKM]?)(?:F)?(?:[+]?/\d+V[+]?)?",s or "")
    if not m:
        return None
    return float(m[1])*{"":1,"p":1e-12,"n":1e-9,"u":1e-6,"µ":1e-6,"k":1e3,"K":1e3,"M":1e6}[m[2]]


def probes(parts,wanted,pins):
    byref=defaultdict(list)
    for (ref,pad),name in wanted.items():
        byref[ref].append(name)
    outcomes={}
    for ref,nets in sorted(byref.items()):
        p=parts[ref]
        rails=[n for n in nets if RAIL.fullmatch(n)]
        val=quantity(p.get("value"))
        if re.fullmatch("R[0-9]+",ref) and val and len(nets)==2 and len(rails)==1:
            # Mirror pull-downs. Apply a generic 3.3 V logic driver and 100 pF test load.
            y=simulate(3.3,val,100e-12)
            outcomes[ref]=dict(test="pull",passTest=ok(y,3.3),data=y)
        elif re.fullmatch("C[0-9]+",ref) and val and len(rails)==len(nets)==2 and "GND" in nets:
            y=bypass(val)
            outcomes[ref]=dict(test="storage",passTest=y["step"]<=.1,data=y)
        elif ref.startswith("Q") and {"G","D","S"}<=pins[ref].keys() and len(set(nets))==3:
            driver=pins[ref]
            def pull(node):
                return [quantity(parts[r].get("value")) for r,n in byref.items()
                        if r.startswith("R") and len(n)==2 and node in n and
                        any(RAIL.fullmatch(k) and k not in (node,"GND") for k in n)]
            lo,hi=pull(driver["S"]),pull(driver["D"])
            if RAIL.fullmatch(driver["G"]) and len(lo)==len(hi)==1 and lo[0] and hi[0]:
                y=translate(lo[0],hi[0])
                outcomes[ref]=dict(test="NMOS translation",passTest=(
                    y["low"]<.75 and y["high"]>4 and y["recover"]>3.5),data=y)
    return outcomes


def points(w):
    return tuple(tuple(float(w.get(a+i)) for a in "xy") for i in ("1","2"))


def line_key(net,w):
    return (net,w.get("layer"),w.get("width"),tuple(sorted(points(w))))


def gaps(net):
    # Two dangling collinear wire stubs with no via or track termination at either free end.
    lines=[w for w in net.findall("wire") if w.get("layer") in ("1","16") and not w.get("curve")]
    ends=Counter((w.get("layer"),p) for w in lines for p in points(w))
    vias=[(float(v.get("x")),float(v.get("y"))) for v in net.findall("via")]
    for i,w in enumerate(lines):
        for u in lines[i+1:]:
            if (w.get("width"),w.get("layer"))!=(u.get("width"),u.get("layer")):
                continue
            for a,b in [points(w),points(w)[::-1]]:
                for c,d in [points(u),points(u)[::-1]]:
                    gap=math.dist(b,c)
                    if not .04<=gap<=.35 or any(ends[w.get("layer"),x]!=1 or x in vias for x in (b,c)):
                        continue
                    if min(math.dist(a,b),math.dist(c,d))<.15:
                        continue
                    if abs(math.dist(a,d)-math.dist(a,b)-gap-math.dist(c,d))<1e-9:
                        yield w,u,a,d


def examine(doc):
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
        elif re.fullmatch("[RC][0-9]+",ref):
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
    measures=probes(parts,wanted,pins)
    for r,m in measures.items():
        if not m["passTest"]:
            add("electrical",r)
    rc=sorted(r for r in refs if re.fullmatch("[RC][0-9]+",r))
    return dict(findings=findings,probes=measures,connected=len(refs),pads=len(wanted),rc=rc,
                noProbe=sorted(refs-measures.keys()),releaseReady=False)


def change_contact(nets,actual,r,pad,target):
    for old,node in actual[r,pad]:
        nets[old].remove(node)
    nets[target].insert(0,ET.Element("contactref",element=r,pad=pad))


def plan(data):
    doc=parse_pair(data)
    report=examine(doc)
    if not report["findings"] or not all(report["findings"].values()):
        return report,data
    parts,elements,nets,wanted,actual,pins=connectivity(doc)
    for op in report["findings"].values():
        kind,r,*args=op
        if kind=="value":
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
    return report,dict(data,brd=serial(doc)["brd"])


def read_pair(p):
    return {e:(p/("project."+e)).read_bytes() for e in ("sch","brd")}


def repair(data,dest):
    check(not dest.exists(),"output exists")
    report,after=plan(data)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        folder=Path(tmp)/"pair"
        folder.mkdir()
        for ext,raw in after.items():
            (folder/("project."+ext)).write_bytes(raw)
        saved=read_pair(folder)
        check(saved==after and data["sch"]==saved["sch"],"unexpected persistence")
        if saved!=data:
            check(not examine(parse_pair(saved))["findings"],"unresolved")
        (folder/"review.json").write_bytes(pack(report))
        folder.rename(dest)
    return report


if __name__=="__main__":
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument("pair",type=Path)
    p.add_argument("--repair-copy",type=Path)
    a=p.parse_args()
    raw=read_pair(a.pair)
    print(pack(repair(raw,a.repair_copy) if a.repair_copy else examine(parse_pair(raw))).decode())
