"""Post-trial guards. Only matching local annotation templates may embellish recovered instances."""
from copy import deepcopy
from decimal import Decimal
from xml.etree.ElementTree import tostring
from engine import inspect,persist
from power import parse_pair,serial,pack


def inherited_style(pair,ref):
    doc=parse_pair(pair)
    sheet=doc["sch"]
    parts={e.get("name"):e for e in sheet.findall(".//parts/part")}
    instances=sheet.findall(".//instances/instance")
    target,=[x for x in instances if x.get("part")==ref]
    if len(target) or target.get("smashed"):
        return pair
    def layout(x):
        part=parts[x.get("part")]
        symbols=[g.get("symbol") for lib in sheet.findall(".//schematic/libraries/library")
                 if lib.get("name")==part.get("library") and lib.get("urn")==part.get("library_urn")
                 for ds in lib.findall("./devicesets/deviceset") if ds.get("name")==part.get("deviceset")
                 for g in ds.findall("./gates/gate") if g.get("name")==x.get("gate")]
        shape=symbols[0] if len(symbols)==1 else (part.get("deviceset"),part.get("device"))
        return (part.get("library"),part.get("library_urn"),shape,x.get("gate"),x.get("rot"),x.get("mirror"))
    def translate(obj,sign):
        attrs=deepcopy(obj.findall("attribute"))
        for a in attrs:
            for k in ("x","y"):
                delta=Decimal(a.get(k))+sign*Decimal(obj.get(k))
                a.set(k,format(delta.normalize(),"f"))
        return attrs
    candidates=[]
    for item in instances:
        if item is target or layout(item)!=layout(target):
            continue
        if item.get("smashed")!="yes" or sorted(a.get("name") for a in item.findall("attribute"))!=["NAME","VALUE"]:
            return pair
        candidates.append(translate(item,-1))
    if len(candidates)<2 or len({tuple(tostring(x) for x in group) for group in candidates})!=1:
        return pair
    target.set("smashed","yes")
    for attr in candidates[0]:
        for k in ("x","y"):
            attr.set(k,format((Decimal(attr.get(k))+Decimal(target.get(k))).normalize(),"f"))
        target.append(attr)
    return dict(pair,sch=serial(doc)["sch"])


def review(data,cards,evidence=None,dest=None):
    report,proposed=inspect(data,cards,evidence)
    if not proposed:
        return report
    if evidence is None and any(reason!="library" for reason in report.get("why",{}).values()):
        report["reviewOnly"]="load or symmetry assumption requires independent confirmation"
        return report
    findings=report["findings"]
    if len(findings)==1 and next(iter(findings)).startswith("lost:"):
        proposed=inherited_style(proposed,next(iter(findings)).split(":",1)[1])
    if dest is None:
        return report
    def verify(saved):
        follow,_=inspect(saved,cards,evidence)
        report["residual"]=sorted(follow["findings"])
        return not report["residual"] and not follow["sim"]["weak"]
    if verify(proposed):
        persist(dest,proposed,verify)
        report["written"]=True
    return report
