"""Daily policy, evaluated separately from the original paired trial."""
from pathlib import Path
from collections import Counter
import argparse
from recover import (audit,models,pack,parse_pair,electrical_data,rail,persist,verify_geometry)
from residual import xy,pose,point


def anomalies(doc):
    # Treat an unattached branch as a warning. It does not identify a part/value.
    issues=[]
    for sig in doc["brd"].findall(".//signals/signal"):
        if sig.find("wire") is not None and len(sig.findall("contactref"))<2:
            issues.append("single-contact trace")
    sch=doc["sch"]
    libraries={l.get("name"):l for l in sch.findall(".//schematic/libraries/library")}
    part={p.get("name"):p for p in sch.findall(".//parts/part")}
    pin_positions={}
    for sym in sch.findall(".//instances/instance"):
        r=sym.get("part")
        p=part[r]
        lib=libraries[p.get("library")]
        ds=next(x for x in lib.findall("devicesets/deviceset") if x.get("name")==p.get("deviceset"))
        gate=next(x for x in ds.findall("gates/gate") if x.get("name")==sym.get("gate"))
        shape=next(x for x in lib.findall("symbols/symbol") if x.get("name")==gate.get("symbol"))
        for pin in shape.findall("pin"):
            pin_positions[r,sym.get("gate"),pin.get("name")]=pose(xy(pin),sym,xy(sym))
    for n in sch.findall(".//nets/net"):
        for seg in n.findall("segment"):
            if seg.find("wire") is None or seg.find("label") is not None:
                continue
            degree=Counter(point(float(w.get("x"+i)),float(w.get("y"+i)))
                           for w in seg.findall("wire") for i in "12")
            pins=[pin_positions.get((x.get("part"),x.get("gate"),x.get("pin"))) for x in seg.findall("pinref")]
            # Unlabelled signal test stubs are common. Only flag remaining free ends on supplies.
            if not pins or (rail(n.get("name")) is not None and None not in pins and set(pins)<=degree.keys()
                        and any(v==1 and k not in pins for k,v in degree.items())):
                issues.append("unattached wire")
    return dict(Counter(issues))


def review(data,cards,dest=None):
    result,after=audit(data,cards)
    # Check geometry after provisional reconstruction, before publishing any copy.
    issues=anomalies(electrical_data(parse_pair(after or data)))
    if issues:
        result["warnings"]=issues
        result["findings"]["unresolved-wire"]=None
    if issues or any(r!="library" for r in result.get("basis",{}).values()):
        result["manual"]=True
        return result
    if after is None or dest is None:
        return result
    def accepted(saved):
        verify_geometry(saved,result.get("reconstructed",[]))
        post,_=audit(saved,cards)
        result["residual"]=sorted(post["findings"])
        return not post["findings"] and not post["simulation"]["weak"] and not anomalies(
            electrical_data(parse_pair(saved)))
    if accepted(after):
        persist(dest,after,accepted)
        result["written"]=True
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser()
    for arg in ("sch","brd","models"):
        p.add_argument(arg,type=Path)
    p.add_argument("--repair-copy",type=Path)
    a=p.parse_args()
    print(pack(review(dict(sch=a.sch.read_bytes(),brd=a.brd.read_bytes()),models(a.models),a.repair_copy)).decode())
