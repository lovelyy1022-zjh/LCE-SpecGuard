"""A copy-on-write repair policy. The caller never passes the reference pair to the blind arm."""
import math
import re
from copy import deepcopy
from power import (parse_pair,electrical_data,features,serial,connectivity,rail,check,number,coupled,
                   power_integrity,transient)
from intent import structural,apply,persist,library,infer
from eagle_spice import points

# Defaults for the test load class, NOT a product specification.
E_SERIES=(10,22,47,100,220,470,1000,2200,4700,6800,10000,22000,47000)


def capacitor_intent(info,measurements):
    choices={}
    for net,m in measurements.items():
        for r,v in m["values"].items():
            if library(info[r]):
                continue
            pkg=info[r]["pkg"]
            # Separate the fast bypass charge constraint from the shared bulk step.
            if "0603" in pkg and v<.020*100e-9/.025:
                target=next(c for c in E_SERIES if c*1e-9>=.020*100e-9/.025)
                choices[r]=(f"{target/1000:g}uF","local 20mA / 100ns charge budget")
            elif "0805" in pkg and m["mV"]>10:
                other=[c for k,c in m["values"].items() if k!=r]
                for c in E_SERIES:
                    if c*1e-9>v and transient(tuple(sorted(other+[c*1e-9])))<=10:
                        choices[r]=(f"{c/1000:g}uF","first candidate within 10mV bulk envelope")
                        break
    return choices


def dangling(doc):
    # Isolated supply symbols with a wire but no connected load or net label.
    parts={x.get("name"):x for x in doc["sch"].findall(".//parts/part")}
    found=[]
    for n in doc["sch"].findall(".//nets/net"):
        if rail(n.get("name")) is None:
            continue
        for seg in n.findall("segment"):
            pins=seg.findall("pinref")
            if len(pins)==1 and seg.find("wire") is not None and seg.find("label") is None:
                p=parts[pins[0].get("part")]
                if not p.get("device") and re.search("GND|VCC|VDD|[0-9]V",p.get("deviceset","")):
                    found.append(n.get("name"))
    return found


def match_history(doc,old,r,row,pcb_only=False):
    # Only restore a component whose old pad/package and wire anchors still fit.
    part=old["sch"].find(f".//parts/part[@name='{r}']")
    element=old["brd"].find(f".//elements/element[@name='{r}']")
    if part is None or element is None or part.get("value")!=row["value"] or element.get("value")!=row["value"]:
        return None
    if element.get("package")!=row["package"] or not re.fullmatch("[RC][0-9]+",r):
        return None
    candidate=deepcopy(doc)
    current=candidate["brd"].find(".//elements")
    if any(math.hypot(float(e.get("x"))-float(element.get("x")),float(e.get("y"))-float(element.get("y")))<.25
           for e in current.findall("element")):
        return None
    current.append(deepcopy(element))
    old_map=connectivity(old)[3]
    if pcb_only:
        now_map=connectivity(candidate)[3]
        if {k:v for k,v in now_map.items() if k[0]==r}!={k:v for k,v in old_map.items() if k[0]==r}:
            return None
    else:
        instances=old["sch"].findall(f".//instance[@part='{r}']")
        sheets=candidate["sch"].findall(".//sheets/sheet")
        if len(instances)!=1 or len(sheets)!=1:
            return None
        candidate["sch"].find(".//parts").append(deepcopy(part))
        sheets[0].find("instances").append(deepcopy(instances[0]))
        nrefs=0
        def segments(seg):
            return {tuple(sorted(points(w))) for w in seg.findall("wire")}
        for n in old["sch"].findall(".//nets/net"):
            for seg in n.findall("segment"):
                for pin in seg.findall(f"pinref[@part='{r}']"):
                    targets=[s for t in sheets[0].findall("./nets/net") if t.get("name")==n.get("name")
                             for s in t.findall("segment") if segments(seg) and segments(s)==segments(seg)]
                    if len(targets)!=1:
                        return None
                    targets[0].append(deepcopy(pin))
                    nrefs+=1
        if nrefs!=2:
            return None
        for signal in old["brd"].findall(".//signals/signal"):
            for contact in signal.findall(f"contactref[@element='{r}']"):
                targets=[s for s in candidate["brd"].findall(".//signals/signal") if s.get("name")==signal.get("name")]
                if len(targets)!=1 or not segments(signal).intersection(segments(targets[0])):
                    return None
                targets[0].append(deepcopy(contact))
    try:
        if structural(candidate):
            return None
    except (KeyError,ValueError):
        return None
    return candidate


def encode(work,original):
    names={l.get("urn"):l.get("name") for l in original["sch"].findall(".//schematic/libraries/library") if l.get("urn")}
    for el in work["sch"].findall(".//schematic/libraries/library"):
        if el.get("urn"):
            el.set("name",names[el.get("urn")])
    for part in work["sch"].findall(".//parts/part"):
        if part.get("library_urn"):
            part.set("library",names[part.get("library_urn")])
    return serial(work)


def inspect(data,cards,evidence=None):
    raw=parse_pair(data)
    doc=electrical_data(raw)
    issues=structural(doc)
    info=features(doc)
    report=dict(connected=len(info),findings=issues,written=False,releaseReady=False)
    old=items=None
    if evidence is not None:
        items,old=evidence
    absent=set(items or {})-info.keys()
    if len(absent)>1:
        report["findings"]={"lost:"+r:None for r in sorted(absent)}
        return report,None
    if absent or (len(issues)==1 and next(iter(issues)).startswith("missing:")):
        r=next(iter(absent)) if absent else next(iter(issues)).split(":",1)[1]
        report["findings"]={("lost:" if absent else "missing:")+r:None}
        if old is None or r not in items:
            return report,None
        rebuilt=match_history(doc,old,r,items[r],not absent)
        if rebuilt is None:
            return report,None
        report["basis"]="matching historical fragment and BOM"
        return report,encode(rebuilt,raw)
    if not issues:
        sim=coupled(info,cards)
        pdn=power_integrity(info)
        report.update(sim=sim,pdn=pdn)
        if items is None:
            issues,why=infer(info,sim)
            for r,(value,reason) in capacitor_intent(info,pdn).items():
                issues["common:"+r]=("both",r,value)
                why[r]=reason
            report["why"]=why
            orphan=dangling(doc)
            if orphan:
                issues["orphan-wire"]=None
                report["unattached"]=orphan
        else:
            for r,x in info.items():
                if not x["kind"]:
                    continue
                if r not in items or x["pkg"]!=items[r]["package"]:
                    issues["conflict:"+r]=None
                elif number(x["value"])!=number(items[r]["value"]):
                    issues["common:"+r]=("both",r,items[r]["value"])
        report["findings"]=issues
    if not issues or not all(issues.values()):
        return report,None
    apply(doc,issues)
    copy=encode(doc,raw)
    if not any(op[0]=="both" for op in issues.values()):
        copy["sch"]=data["sch"]
    return report,copy


def repair(data,dest,cards,evidence=None):
    report,candidate=inspect(data,cards,evidence)
    if candidate is not None:
        def verify(pair):
            follow,_=inspect(pair,cards,evidence)
            report["residual"]=sorted(follow["findings"])
            return not report["residual"] and not follow["sim"]["weak"]
        if verify(candidate):
            persist(dest,candidate,verify)
            report["written"]=True
    return report
