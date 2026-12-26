"""Check contact with actual stored GND after independent native reopening."""
import sys
from role_fixture import HERE,load,need
from dual_grade import canon


def contact(snapshot,state):
    sys.path.insert(0,str(HERE.parents[1]/"witness09"/"native"))
    from grade_fill import measure
    source,=snapshot["source"]
    copper,=snapshot["copper"]
    need(source["net"]=="GND" and source["id"]==copper["owner"],"unexpected return")
    pads=[dict(id=p["id"],x=p["x"],y=p["y"],hole=p["hole"],n=p["net"],z=p["layer"],
               rot=p["rotation"]) for p in snapshot["pads"] if p["net"]=="GND"]
    data=dict(board=state["pcb"],pads=pads,copper=[dict(copper,net=source["net"])])
    selected=[p["id"] for p in snapshot["pins"] if p["net"]=="GND"]
    target=selected[0] if selected else pads[0]["id"]
    observations=[measure(data,target,k)[2] for k in (1,.5,.25)]
    need(all((o["reachable"],o["connected"])==(observations[0]["reachable"],
             observations[0]["connected"]) for o in observations),"unstable contact")
    return observations[-1]


def verify_contact(job):
    before=load(job/"material/observed.json")
    after=load(job/"extension/physical.json")
    raw=contact(before,load(job/"confirmed.json"))
    final=contact(after,load(job/"extension/reopened.json"))
    pins=after["pins"]
    omit={p["id"] for p in pins}
    result=dict(originallyConnected=raw["reachable"],beforeCount=raw["pads"],
                finalCount=final["pads"],finallyConnected=final["reachable"],
                registered=len(pins)==2 and all(p["registered"] and p["matched"] for p in pins),
                targetConnected=bool([p for p in pins if p["net"]=="GND"]) and final["connected"],
                unselectedPadsSame=canon(before["pads"])==canon([p for p in after["pads"]
                                                               if p["id"] not in omit]),
                pourBoundaryAndRulesSame=canon(before["source"])==canon(after["source"]))
    result["passed"]=bool(raw["pads"]+1==final["pads"]==final["reachable"]
        and all(result[k] for k in ("registered","targetConnected","unselectedPadsSame",
                                   "pourBoundaryAndRulesSame")))
    return result
