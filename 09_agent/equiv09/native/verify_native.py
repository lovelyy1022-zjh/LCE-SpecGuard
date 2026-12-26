"""Independent verification of captured copy states. No editor writes."""
import argparse
from pathlib import Path
from fixture import (read, tree, normalized, need, find_site, plan_four, ends, NEW, PART)
import json


def validate(src,out):
    injection=read(out,"inject")
    change=read(out,"build")
    route=read(out,"route")
    base=injection["original"]
    missing=injection["missing"]
    placed=change["placed"]
    gap=change["gap"]
    final=route["final"]
    again=read(out,"again")
    need(tree(src.parent)==read(out,"job/original"),"source changed")
    need(base["stack"]==[1,2],"wrong source layers")
    site,=find_site(missing["sch"],missing["pcb"])["candidates"]
    need(site["footprint"]=="R0603","geometry")
    target=lambda c:c.get("designator") in ("R8",NEW)

    def without(items):
        return normalized([c for c in items if not target(c)])

    def pads(state):
        # Global pad records have no designator. Use the parent's primitive ID and
        # require exactly two owned pads on both intact and rebuilt boards.
        owners=[c["primitiveId"] for c in state["pcb"]["components"] if target(c)]
        keep, owned=[], []
        for pad in state["pcb"]["pads"]:
            if any(pad["primitiveId"].startswith(key) for key in owners):
                owned.append({k:v for k,v in pad.items() if k not in ("primitiveId","componentId")})
            else:
                keep.append(pad)
        need(len(owned)==2*len(owners),"pad ownership")
        return normalized(keep),normalized(owned)

    def nodes(state):
        return normalized({net:[dict(p,designator="R8" if p["designator"]==NEW else p["designator"])
                          for p in pins] for net,pins in state["sch"]["netlist"]["nets"].items()})

    def component(state,side):
        c,=[x for x in state[side]["components"] if target(x)]
        need(c["designator"]==("R8" if state is base else NEW),"wrong reference")
        need(c["footprint"]=="R0603" and
             [c["x"],c["y"]]==site["schematic" if side=="sch" else "pcb"],"location")
        if side=="sch":
            need(c["componentName"]==PART,"part")
            return c["value"], c["rotation"], c["mirror"], sorted(
                (p["pinNumber"],p["x"],p["y"]) for p in c["pins"])
        return c["layer"], c["rotation"], sorted(
            (p["padNumber"],p["net"]) for p in c["pads"])

    for state in (missing,placed,final,again):
        for side in ("sch","pcb"):
            need(without(base[side]["components"])==without(state[side]["components"]),"unselected "+side)
            if state is missing:
                need(not any(target(x) for x in state[side]["components"]),"missing")
            else:
                need(component(state,side)==component(base,side),"terminal drift")
        need(pads(base)[0]==pads(state)[0],"unselected pad drift")
        if state is not missing:
            need(pads(base)[1]==pads(state)[1],"rebuilt pad geometry")
        for side,keys in [("sch",("netFlags","netLabels","wires")),("pcb",("outline","netNames"))]:
            for k in keys:
                need(normalized(base[side][k])==normalized(state[side][k]),"drift "+k)
        if state is not missing:
            need(state["stack"]==[1,2,15,16] and nodes(state)==nodes(base),"stack or netlist")
            values=state["values"].copy()
            values["R8"]=values.pop(NEW)
            need(values==base["values"],"BOM mismatch")
            need(normalized(state["erc"]["violations"])==normalized(base["erc"]["violations"]),"ERC")
    for k in ("lines","vias"):
        for state in (missing,placed):
            need(normalized(base["pcb"][k])==normalized(state["pcb"][k]),"unexpected copper change")
    for k in ("components","pads","outline","lines","vias","netNames"):
        need(normalized(route["undone"][k])==normalized(gap[k]),"rollback mismatch")
    cut,=[c for c in base["pcb"]["lines"] if c not in gap["lines"]]
    need(cut["net"]=="CONT2" and len(gap["lines"])+1==len(base["pcb"]["lines"]),"gap")
    plan=plan_four(gap,change["drc"])
    pt=lambda p:tuple(round(x,3) for x in p)
    track=lambda z,a,b:(z,*sorted((pt(a),pt(b))))
    for state in (final,again):
        added={}
        for k in ("lines","vias"):
            now=state["pcb"][k]
            need(all(x in now for x in gap[k]),"changed unselected copper")
            added[k]=[x for x in now if x not in gap[k]]
            need(all(x["net"]==plan["net"] for x in added[k]),"wrong net")
        need(sorted(pt((v["x"],v["y"])) for v in added["vias"])==sorted(map(pt,plan["vias"]))
             and all(v["diameter"]==plan["diameter"] and v["holeDiameter"]==plan["hole"]
                     for v in added["vias"]),"vias")
        need(sorted(track(l["layer"],*ends(l)) for l in added["lines"])==
             sorted(track(*t) for t in plan["tracks"]) and
             all(l["lineWidth"]==plan["width"] for l in added["lines"]),"tracks")
    drc=[s["drc"]["detailed"]["totalCount"] for s in (base,missing,placed,change,final,again)]
    # The original and both-missing states are each internally consistent.
    # Only the cross-domain residual endpoint probe distinguishes the omission.
    need(drc==[0,0,0,2,0,0] and
         route["reject"]["detailed"]["totalCount"]==2,"unexpected DRC")
    return dict(knownPart=PART,temporary=NEW,siteSupport=site["support"],drc=drc,
                reopened=True,rollback=True,originalUnchanged=True,unselectedUnchanged=True,
                erc=again["erc"]["byRule"],layers=again["stack"],tracks=len(plan["tracks"]),
                vias=len(plan["vias"]),releaseReady=False)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("source",type=Path)
    p.add_argument("directory",type=Path)
    a=p.parse_args()
    print(json.dumps(validate(a.source.resolve(strict=True),a.directory),indent=2))
