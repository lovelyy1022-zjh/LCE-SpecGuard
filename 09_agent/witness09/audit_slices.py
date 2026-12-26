"""Secondary audit after scoring. Never imported by the blind review or verifier."""
from pathlib import Path
from collections import Counter
import copy
import json
import math
import re
import sys

from experiment import read, source, group, parse_pair, features, electrical_data, digest
from bench import remove, serial
from reason import library
from inspector import nominal


def uncertain_library(doc, ref):
    """Restrict the secondary subset to explicitly generic R/C library templates."""
    p=next(x for x in doc["sch"].findall(".//parts/part") if x.get("name")==ref)
    name=p.get("deviceset","")
    if not re.fullmatch(r"(?:CAP(?:ACITOR)?(?:_CERAMIC)?|C|R|RES(?:ISTOR)?)(?:_US)?",name,re.I):
        return False
    if p.get("technology") or not re.fullmatch(r"[-_A-Z0-9.]*",p.get("device",""),re.I):
        return False
    if re.search(r"\d(?:[kK]\d*|[pnuµ]F|OHM|Ω)",p.get("device",""),re.I):
        return False
    for lib in doc["sch"].findall(".//schematic/libraries/library"):
        if lib.get("name")!=p.get("library"):
            continue
        for ds in lib.findall("./devicesets/deviceset"):
            if ds.get("name")!=name:
                continue
            for variant in ds.findall("./devices/device"):
                if variant.get("name")!=p.get("device"):
                    continue
                if any(a.get("value") for a in variant.findall(".//attribute")):
                    return False
                return True
    return False


def indistinguishable(doc, ref, key, kind):
    # A second possible original with the exact same observed bytes after dual deletion.
    # Never add these counterfactuals to any performance denominator.
    alt=copy.deepcopy(doc)
    a=next(x for x in alt["sch"].findall(".//parts/part") if x.get("name")==ref)
    b=next(x for x in alt["brd"].findall(".//elements/element") if x.get("name")==ref)
    if a.get("value")!=b.get("value"):
        return False
    original=features(electrical_data(doc))[ref]["value"]
    from recover import number
    for label in (("4700","10000") if kind=="R" else ("100nF","1uF")):
        if not math.isclose(number(original),number(label)):
            a.set("value",label)
            b.set("value",label)
            break
    remove(alt,ref)
    pair=serial(alt)
    return digest(pair["sch"]+pair["brd"])[:20]==key


def slices(root):
    labels=read(root/"labels.json")
    scores=read(root/"scored.json")
    summary=read(root/"results.json")
    if digest((root/"labels.json").read_bytes())!=summary["seal"]["labels"]:
        raise ValueError("label drift")
    flags={}
    for i in sorted({x["board"] for x in labels.values()}):
        doc=parse_pair(source(root,i))
        info=features(electrical_data(doc))
        for k,x in labels.items():
            if x["board"]!=i or not (x.get("unique") and x.get("generic")):
                continue
            r=x["sites"][0][5:]
            z=info[r]
            donors=[y for u,y in info.items() if u!=r and y["kind"]==z["kind"]
                    and y["pkg"]==z["pkg"] and len(y["nodes"])==2
                    and not (library(y) or nominal(y["kind"],y["device"]))]
            flags[k]=dict(plain=uncertain_library(doc,r),noDonor=not donors,
                          isolated=x["isolated"],noSame=not x["same"],kind=z["kind"],
                          identical=indistinguishable(doc,r,k,z["kind"]))
    out={}
    for arm,rows in scores.items():
        if group(rows)!=summary[arm]["all"] or len(labels)!=len(rows) or {r["key"] for r in rows}!=labels.keys():
            raise ValueError("score drift")
        cases=[r for r in rows if r["key"] in flags]
        if group(cases)["n"]!=summary[arm]["genericUnique"]["n"]:
            raise ValueError("population drift")
        def report(items):
            return dict(**group(items),projects=len({r["board"] for r in items}))
        s=out[arm]=dict()
        for flag in ("plain","isolated","noSame","noDonor","identical","narrow","R","C"):
            def eligible(f):
                if flag=="narrow":
                    return all(f[k] for k in ("plain","isolated","noDonor","noSame"))
                return f["kind"]==flag if flag in ("R","C") else f[flag]
            s[flag]=report([r for r in cases if eligible(flags[r["key"]])])
        s["generic"]=report(cases)
        s["written"]=report([r for r in rows if r["written"]])
        s["nonEquivalent"]=dict(Counter(r["kind"] for r in rows if r["written"] and not r["equivalent"]))
        s["gateOnCopies"]={k:report([r for r in rows if r["written"] and r["gate"]==k])
                           for k in ("pass","review","block")}
        if arm=="new":
            s["proposals"]=sum(r["anchored"] for r in cases)
            s["values"]=sum(r["valueHit"] for r in cases)
    pairs=[(r,s) for r,s in zip(scores["old"],scores["new"],strict=True)]
    if any(r["key"]!=s["key"] for r,s in pairs):
        raise ValueError("unpaired inputs")
    out["paired"]={f:dict(gain=sum(not r[f] and bool(s[f]) for r,s in pairs),
                          loss=sum(bool(r[f]) and not s[f] for r,s in pairs))
                   for f in ("correct","equivalent","fixed")}
    return out


if __name__=="__main__":
    print(json.dumps(slices(Path(sys.argv[1])),indent=2,sort_keys=True))
