"""Derive GND connectivity from actual fill areas and thermal strokes. Units are mil."""
import argparse
from collections import Counter
import hashlib
import json
from math import ceil, cos, sin, tan, radians, dist, isfinite
from pathlib import Path

from shapely import union_all, affinity
from shapely.geometry import LineString, Point, Polygon


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(p):
    return json.loads(p.read_bytes())


def outline(commands, step):
    """Flatten the actual CBB path. In this API build poured coordinates are in 10 mil."""
    require(len(commands)>=5 and 0<step<=5,"bad path")
    result=[]
    def point(i):
        v=tuple(commands[k]*10 for k in (i,i+1))
        require(all(isfinite(n) for n in v),"nonfinite")
        return v
    result.append(point(0))
    index=2
    mode=None
    while index<len(commands):
        if isinstance(commands[index],str):
            mode=commands[index]
            index+=1
        if mode=="L":
            result.append(point(index))
            index+=2
        elif mode=="ARC":
            start=result[-1]
            end=point(index+1)
            angle=commands[index]
            require(0<abs(angle)<360 and start!=end,"bad arc")
            dx,dy=end[0]-start[0],end[1]-start[1]
            shift=.5/tan(radians(angle/2))
            cx=(start[0]+end[0])/2-dy*shift
            cy=(start[1]+end[1])/2+dx*shift
            x,y=start[0]-cx,start[1]-cy
            count=ceil(abs(angle)/step)
            for k in range(1,count):
                a=radians(angle*k/count)
                result.append((cx+x*cos(a)-y*sin(a), cy+x*sin(a)+y*cos(a)))
            result.append(end)
            index+=3
        else:
            raise ValueError("unsupported fill encoding")
    return result


def region(piece, step=1):
    paths=[outline(cmd,step) for cmd in piece["paths"]]
    require(paths,"empty fill")
    if piece["fill"]:
        require(piece["width"]==0,"ambiguous surface stroke")
        rings=[Polygon(path) for path in paths]
        require(all(p.is_valid and p.area>0 for p in rings),"invalid ring")
        shell=max(rings,key=lambda g:g.area)
        holes=[p for p in rings if p is not shell]
        require(all(shell.covers(p) for p in holes),"unresolved outer boundaries")
        combined=union_all(holes)
        require(abs(combined.area-sum(p.area for p in holes))<1e-5,"overlapping cavities")
        return shell.difference(combined)
    require(piece["width"]>0,"missing stroke")
    return union_all([LineString(path).buffer(piece["width"]*5,quad_segs=64) for path in paths])


def probe(pad):
    # A narrow collar immediately outside the through-hole is a conservative contact
    # witness. Avoid replacing the native electrode with its bounding rectangle.
    hole=pad["hole"]
    require(pad["z"]==12 and hole and pad["n"]=="GND","unsupported terminal")
    if hole[0]=="ROUND":
        bore=Point(0,0).buffer(hole[1]/2,quad_segs=64)
    elif hole[0]=="SLOT":
        w,h=hole[1:]
        a,b=max(0,w-h)/2,max(0,h-w)/2
        bore=LineString([(-a,-b),(a,b)]).buffer(min(w,h)/2,quad_segs=64)
    else:
        raise ValueError("unsupported hole")
    bore=affinity.translate(affinity.rotate(bore,pad["rot"],origin=(0,0)),pad["x"],pad["y"])
    return bore,bore.buffer(1).difference(bore)


def measure(snapshot, target, step=1):
    board=snapshot["board"]
    require(not board["vias"] and not board["counts"]["arcs"] and
            not any(l["net"]=="GND" for l in board["lines"]),"additional GND path")
    obj,=snapshot["copper"]
    require(obj["layer"]==1 and obj["net"]=="GND","unknown source")
    pieces=obj["pieces"]
    require(sum(p["fill"] for p in pieces)==1,"one filled region required")
    pads={p["id"]:probe(p) for p in snapshot["pads"] if p.get("n")=="GND"}
    require(target in pads and len(pads)>1,"no ground pads")
    body=union_all([region(p,step) for p in pieces])
    metal=body.difference(union_all([b for b,_ in pads.values()]))
    components=[metal] if metal.geom_type=="Polygon" else list(metal.geoms)
    clusters=[{k for k,(_,ring) in pads.items() if ring.intersection(c).area>.01} for c in components]
    main=max(clusters,key=len)
    missing=set(pads)-main
    return metal, missing, dict(pads=len(pads),reachable=len(main),connected=target in main,
        thermalStrokes=sum(not x["fill"] for x in pieces),
        closedContours=sum(len(x["paths"]) for x in pieces if x["fill"]),
        clearanceMil=round(metal.distance(pads[target][1]),3),areaMM2=round(metal.area*.0254**2,4))


def verify(job, archive):
    stamp=read(job/"verified.json")
    require(stamp["closed"] and stamp["archive"]==hashlib.sha256(archive.read_bytes()).hexdigest(),
            "archive drift or session active")
    trial=read(job/"challenge.json")
    again=read(job/"reopen.json")
    target=trial["target"]
    order=("original","isolated","restored","saved","regenerated")
    data={k:(trial if k in trial else again)[k] for k in order}
    variants={}
    for k,d in data.items():
        m,missing,summary=measure(d,target)
        require(missing==({target} if k=="isolated" else set()),"unexpected terminal connectivity")
        _,check,_=measure(d,target,.5)
        require(missing==check,"arc tolerance sensitivity")
        variants[k]=(m,summary)
    first=data["original"]
    for k,d in data.items():
        for table in ("lines","components","vias","pads","outline","netNames"):
            require(same(first["board"][table],d["board"][table]),"unselected "+table)
        require(same(first["pads"],d["pads"]),"terminal drift")
        require(len(d["rules"])==len(first["rules"])+(k=="isolated"),"keepout drift")
        if k!="isolated":
            require(variants["original"][0].symmetric_difference(variants[k][0]).area<1e-4,"fill changed")
            require(same(first["drc"]["detailed"]["violations"],d["drc"]["detailed"]["violations"]),"DRC drift")
    for key in ("components","wires","netLabels","netFlags"):
        require(same(trial["schematic"][key],again["schematic"][key]),"schematic drift")
    require(same(trial["schematic"]["netlist"]["nets"],again["schematic"]["netlist"]["nets"]),"netlist drift")
    require(same(trial["checks"]["violations"],again["checks"]["violations"]),"ERC drift")
    fault=data["isolated"]["drc"]["detailed"]
    new=[v["position"] for v in fault["violations"] if v["errorType"]=="No Connection"]
    pad,=[p for p in first["pads"] if p["id"]==target]
    require(any(dist((t["x"],t["y"]),(pad["x"],pad["y"]))<1 for t in new),"missing native witness")
    return dict(stages={k:r for k,(_,r) in variants.items()},
                drc=[data[k]["drc"]["detailed"]["totalCount"] for k in order],
                erc=[x["checks"]["totalCount"] for x in (trial,again)],originalUnchanged=True,
                unselectedUnchanged=True,reopened=True,sessionsClosed=True,releaseReady=False)


def same(a,b):
    if isinstance(a,list) and isinstance(b,list):
        return Counter(json.dumps(x,sort_keys=True) for x in a)==Counter(json.dumps(x,sort_keys=True) for x in b)
    return a==b


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("archive",type=Path)
    p.add_argument("jobs",nargs="+",type=Path)
    args=p.parse_args()
    print(json.dumps([verify(q,args.archive) for q in args.jobs],indent=2))
