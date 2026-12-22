"""Read-only localization from a JLCEDA schematic + PCB snapshot. Do not guess value or identity."""
from collections import Counter,defaultdict
from itertools import combinations
from pathlib import Path
import json
import math
import sys


def find_site(sch,pcb):
    pitches=defaultdict(list)
    symbols={c["designator"]:c for c in sch["components"] if len(c["pins"])==2}
    terminals=[(p["x"],p["y"]) for c in sch["components"] for p in c["pins"]]
    for c in pcb["components"]:
        s=symbols.get(c["designator"])
        pads=[(p["x"],p["y"]) for p in pcb["pads"] if p["primitiveId"].startswith(c["primitiveId"])]
        if s and s["footprint"]==c["footprint"] and len(pads)==2:
            pitch=math.dist(*[(p["x"],p["y"]) for p in s["pins"]])
            pitches[c["footprint"]].append((round(pitch,2),round(math.dist(*pads),2)))
    def ends(lines,occupied,allow_bends=False):
        deg=Counter(q for _,q in lines)
        return sorted({(net,q) for net,q in lines if net and (deg[q]==1 or allow_bends) and
                       all(math.dist(q,p)>1 for p in occupied)})
    dangling=ends([(w["net"],tuple(w["line"][i:i+2])) for w in sch["wires"]
                   for i in [0,len(w["line"])-2]],terminals)
    copper=ends([(w["net"],(w[k+"X"],w[k+"Y"])) for w in pcb["lines"] if w["layer"]==1
                 for k in ("start","end")],[(a["x"],a["y"]) for a in pcb["pads"]+pcb["vias"]],True)
    def pairs(pool,length,epsilon):
        for (a,u),(b,v) in combinations(pool,2):
            if a!=b and min(abs(u[0]-v[0]),abs(u[1]-v[1]))<.1 and abs(math.dist(u,v)-length)<=epsilon:
                yield tuple(sorted([a,b])),[round((x+y)/2,1) for x,y in zip(u,v)]
    candidates=[]
    for package,samples in pitches.items():
        for (ss,pp),count in Counter(samples).items():
            if count<2:
                continue
            for nets,loc in pairs(dangling,ss,.1):
                for other,pos in pairs(copper,pp,.25):
                    if nets==other and all(math.dist(pos,(c["x"],c["y"]))>35 for c in pcb["components"]):
                        candidates.append(dict(footprint=package,schematic=loc,pcb=pos,nets=nets,support=count))
    return dict(candidates=candidates,unique=len(candidates)==1,writeAllowed=False)


if __name__=="__main__":
    source=Path(sys.argv[1])
    print(json.dumps(find_site(*(json.loads((source/(k+".json")).read_bytes()) for k in ("sch","pcb")))))
