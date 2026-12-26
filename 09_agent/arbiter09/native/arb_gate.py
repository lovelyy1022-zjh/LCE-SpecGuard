"""Visible-state arbitration, independent of fixture labels and completed operations."""
from copy import deepcopy
import json

from arb_fixture import need,sha
from rescan_run import diagnose,active,targets,acceptable
from visible import project
from plane_review import compare,supports
from plane_contact import contact
from dual_grade import (own,tagged,protect,checks,canon,terminals)
from role_grade import nets


def seal(value):
    return sha(json.dumps(value,allow_nan=False,sort_keys=True,separators=(",",":")).encode())


def correction(state,report):
    """Predict exact permitted object changes, including both views of the pad net."""
    need(targets(report) and report["wrong"] and report["opens"],"pair missing")
    expected=deepcopy(state)
    value,=report["wrong"]
    pin,=report["opens"]
    symbol=tagged(expected["sch"]["components"],value["ref"])
    attr=tagged(expected["attrs"],value["ref"])
    need(attr["value"]==symbol["value"]==value["old"],"unexpected old value")
    attr["value"]=symbol["value"]=symbol["otherProperty"]["Value"]=value["new"]
    body=tagged(expected["pcb"]["components"],pin["ref"])
    for group in (body["pads"],own(expected["pcb"],body)):
        pad,=[p for p in group if str(p["padNumber"])==pin["pin"]]
        need((pad["net"] or "")==pin["old"]=="","pin not detached")
        pad["net"]=pin["new"]
    return expected


def rescan(before,after,report):
    need(report==diagnose(before),"changed proposal")
    expected=correction(before,report)
    protect(expected,after,set())
    need(nets(before)==nets(after),"netlist drift")
    for row in (report["wrong"][0],report["opens"][0]):
        terminals(after,row["ref"])
    result=diagnose(after)
    need(not result["wrong"] and not result["opens"],"incomplete pair")
    need(result["missing"]["review"] and report["missing"]["review"],"lost pending signal")
    need(result["missing"]["hints"]==report["missing"]["hints"],"changed gap")
    need(all(x<=y for x,y in zip(checks(after),checks(before))),"new check failure")
    return result


def arbitration(state,physical):
    """Require either two trace anchors or solid grounded support. Keep all dissent reasons."""
    current=diagnose(state)
    view=project(state)
    normal=current["actions"]
    extra=compare(view,physical)
    grounded=extra["status"]=="geometry_supported"
    result=dict(numbering=current["missing"]["hints"],
                openEnds=current["missing"]["freeEnds"],
                alerts=current["missing"]["review"],pairAnchors=len(normal),
                singleAnchor=extra,actions=[],decision="hold")
    if normal and not grounded:
        result.update(actions=normal,decision="paired")
    elif not normal and grounded:
        spec,=supports(view)
        t=spec["template"]
        ix=spec["signalIndex"]
        mapping={t["numbers"][ix]:spec["signal"],t["numbers"][1-ix]:spec["ground"]}
        plan=dict(ref=spec["ref"],part=t["part"],value=t["value"],peer=t["ref"],
             nets=mapping,layer=t["layer"],footprint=t["footprint"],
             schematic=spec["schematic"],pcb=spec["pcb"],
             evidence=dict(kind="divider_ground",solid=True))
        result.update(actions=[plan],decision="copper")
    if len(result["numbering"])!=1 or [p["ref"] for p in result["actions"]]!=result["numbering"]:
        result.update(actions=[],decision="hold")
    if result["decision"]=="hold":
        result["reason"]="no reference" if not result["numbering"] else "no unique supported part"
    return result


def inspect(before,physical,action,state,actual):
    """Heterogeneous readback. Keep local hypotheses separate from post-hoc identity checks."""
    added=action["ref"]
    protect(before,state,{added})
    terminals(state,added)
    need(acceptable(before,state,dict(actions=[action],wrong=[],opens=[])),"new component invalid")
    pins=actual["pins"]
    need(len(pins)==2 and all(p["registered"] and p["matched"] and p["ref"]==added
                              for p in pins),"missing native pin registration")
    ids={p["id"] for p in pins}
    need(canon(physical["pads"])==canon([p for p in actual["pads"] if p["id"] not in ids]),
         "unselected copper pad changed")
    need(canon(physical["source"])==canon(actual["source"]),"changed copper boundary")
    result=dict(padsRegistered=True,unselectedStable=True,remaining=active(diagnose(state)))
    if "GND" in action["nets"].values():
        start=contact(physical,before)
        final=contact(actual,state)
        need(final["pads"]==start["pads"]+1 and final["connected"] and
             final["reachable"]==final["pads"],"unproved plane connection")
        result.update(beforeContact=start["reachable"],afterContact=final["reachable"])
    need(not result["remaining"],"residual")
    return result
