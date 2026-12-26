"""One-anchor hypothesis on a same-board divider. Never infer a pad from a pour outline."""
import argparse
from itertools import combinations
import json
from math import dist
import sys

from role_fixture import HERE,directory,read_copy,need,load,sha
from present_only import board_contacts,wire_contacts,pose,relation,unique_gap,rail


def oriented(view,signal,template,index):
    """The missing return must point along the continuation of a single trace end."""
    track_sites=board_contacts(view)[signal]
    for p in track_sites:
        neighbors=[tuple(r[k]) for r in view["tracks"] for end,k in (("a","b"),("b","a"))
                   if tuple(r[end])==p]
        if len(neighbors)!=1:
            continue
        src=neighbors[0]
        dx,dy=p[0]-src[0],p[1]-src[1]
        if min(abs(dx),abs(dy))>1e-5 or max(abs(dx),abs(dy))<1:
            continue
        pitch=dist(*template["land"]["offsets"])
        q=tuple(p[i]+v*pitch/dist(p,src) for i,v in enumerate((dx,dy)))
        point_pair=[p,q] if index==0 else [q,p]
        pcb=pose(*point_pair,template["land"],.2)
        if pcb:
            yield p,q,pcb


def supports(view):
    for (a,x),(b,y) in combinations(wire_contacts(view),2):
        if (rail(a)=="return")==(rail(b)=="return"):
            continue
        (signal,s),(ground,g)=((b,y),(a,x)) if rail(a)=="return" else ((a,x),(b,y))
        for t in view["templates"]:
            evidence=relation(t,{a,b},view["templates"])
            if not evidence or evidence[0]!="supply_divider":
                continue
            _,common,idx,_=evidence
            ref=unique_gap(view["symbols"],t["family"])
            if common!=signal or not ref:
                continue
            points=[s,g] if idx==0 else [g,s]
            sch=pose(*points,t["symbol"],.01)
            if not sch:
                continue
            for p,q,pcb in oriented(view,signal,t,idx):
                yield dict(template=t,ref=ref,ground=ground,pcb=pcb,schematic=sch,signal=signal,
                           start=p,end=q,signalIndex=idx)


def envelope(record):
    from shapely.geometry import box
    b=record.get("bbox") or {}
    if isinstance(b,dict) and all(k in b for k in ("minX","minY","maxX","maxY")):
        geom=box(b["minX"],b["minY"],b["maxX"],b["maxY"])
        from shapely.geometry import Point
        if geom.is_valid and geom.area>0 and geom.covers(Point(record["x"],record["y"])):
            return geom
    return None


def compare(view,physical):
    sys.path.insert(0,str(HERE.parents[1]/"witness09"/"native"))
    from grade_fill import region
    from shapely import affinity,union_all
    from shapely.geometry import Point,LineString
    found=list(supports(view))
    result=dict(directionHypotheses=len(found),status="review",writeAuthorized=False)
    if len(found)!=1:
        return result
    item,=found
    t=item["template"]
    origins=[r for r in physical["source"] if r["net"]==item["ground"] and r["layer"]==t["layer"]]
    if len(origins)!=1:
        return result
    poured=[r for r in physical["copper"] if r["owner"]==origins[0]["id"]
            and r["layer"]==t["layer"]]
    if not poured:
        return result
    pads=[p for p in physical["pads"] if p["net"]==item["ground"]]
    # Use a solid surface connected to more than one surviving return pad.
    q=Point(item["end"])
    coverage=[]
    for step in (1,.5,.25):
        surfaces=[region(r,step) for g in poured for r in g["pieces"] if r["fill"]]
        metal=union_all([region(r,step) for g in poured for r in g["pieces"]])
        pieces=[metal] if metal.geom_type=="Polygon" else list(metal.geoms)
        contact=[g for g in pieces if g.covers(q)]
        linked=max((sum(g.distance(Point(p["x"],p["y"]))<25 for p in pads)
                    for g in contact),default=0)
        coverage.append(bool(surfaces and union_all(surfaces).covers(q.buffer(25)) and linked>=2))
    result.update(solidReturn=all(coverage),arcSteps=len(coverage))
    # A copper witness does not certify the component courtyard. Reject missing bounds.
    records=physical["envelopes"]
    geometries=[envelope(r) for r in records]
    complete=len(records)==len(view["footprints"]) and all(g is not None for g in geometries)
    result["boundsComplete"]=complete
    if complete:
        donor,=[r for r in records if r["designator"]==t["ref"]]
        shape=envelope(donor)
        x,y,r=item["pcb"]
        outline=affinity.rotate(shape,r-t["land"]["rotation"],origin=(donor["x"],donor["y"]))
        outline=affinity.translate(outline,x-donor["x"],y-donor["y"])
        result["componentCollisions"]=sum(outline.intersects(g) for g in geometries)
    result["nearbyPadsOrVias"]=sum(min(dist(a,item["start"]),dist(a,item["end"]))<60
                                   for a in view["padViaCenters"])
    result["returnTrackConflicts"]=sum(LineString([r["a"],r["b"]]).distance(q)<40
                                       for r in view["tracks"] if r["net"]!=item["ground"])
    if (result["solidReturn"] and complete and not result["componentCollisions"] and
            not result["nearbyPadsOrVias"] and not result["returnTrackConflicts"]):
        result["status"]="geometry_supported"
    return result


def check(job):
    folder=job/"material"
    record=load(folder/"receipt.json")
    read_copy(folder,record["file"])
    need(record["sessionsClosed"] and record["inputHash"]==sha(read_copy(job,load(job/"input.json"))),
         "copper source")
    return compare(load(job/"candidate/view.json"),load(folder/"observed.json"))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("job")
    print(json.dumps(check(directory(p.parse_args().job))))
