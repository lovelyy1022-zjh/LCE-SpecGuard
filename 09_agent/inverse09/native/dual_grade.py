"""Offline acceptance and optional proof of recovery from the unchanged damaged file."""
import argparse
from collections import Counter
import json
import re
import sys

from dual_fixture import (COMMON, HERE, INDEX, native, directory, load, save, need, read_copy,
                          checked, clone, editor)
from dual_plan import own, tagged, infer, parts_list, nodes
sys.path.insert(0,str(HERE.parents[1]/"net09"/"native"))
from grade_matrix import canon


def local(row):
    """A per-project library key changes when a file is cloned. Device UUID stays fixed."""
    if isinstance(row,dict):
        return {k:local(v) for k,v in row.items() if k!="libraryUuid"}
    if isinstance(row,list):
        return [local(v) for v in row]
    return row


def other_pads(state,refs):
    pcb = state["pcb"]
    controlled = [c for c in pcb["components"] if c["designator"] in refs]
    selected = [p for c in controlled for p in own(pcb,c)]
    need(len(selected)==2*len(controlled),"pad ownership")
    return canon([p for p in pcb["pads"] if p not in selected])


def protect(a,b,refs):
    def keep(rows):
        return canon([r for r in rows if r["designator"] not in refs])
    for side in ("sch","pcb"):
        need(keep(a[side]["components"])==keep(b[side]["components"]),"unselected "+side)
    for key in ("attrs","sc"):
        need(keep(local(a[key]))==keep(local(b[key])),"unselected device "+key)
    for side,keys in (("sch",("wires","netFlags","netLabels")),("pcb",("outline","lines","vias"))):
        for key in keys:
            need(canon(a[side][key])==canon(b[side][key]),"changed "+key)
    need(a["pcb"]["counts"]["arcs"]==b["pcb"]["counts"]["arcs"],"arc count")
    need(Counter(a["pcb"]["netNames"])==Counter(b["pcb"]["netNames"]),"network names")
    need(canon(a["pours"])==canon(b["pours"]),"pour identity")
    need(other_pads(a,refs)==other_pads(b,refs),"unselected pads")


def drc(state):
    report=state["drc"]["detailed"]
    need(report["totalCount"]==len(report["violations"]),"incomplete DRC")
    return report["violations"]


def checks(state):
    erc=state["erc"]
    need(erc["totalCount"]==len(erc["violations"]),"incomplete ERC")
    return len(drc(state)),erc["totalCount"]


def terminals(state,ref):
    sch=tagged(state["sch"]["components"],ref)
    pcb=tagged(state["pcb"]["components"],ref)
    attrs=tagged(state["attrs"],ref)
    part=tagged(state["sc"],ref)
    need(sch["uniqueId"] and sch["uniqueId"]==attrs["uniqueId"],"cross-document ID")
    need(attrs["value"]==sch["value"] and sch["footprint"]==pcb["footprint"],"identity mismatch")
    nets=nodes(state,ref)
    pads=own(state["pcb"],pcb)
    need(len(pads)==len(sch["pins"])==2 and
         {str(p["padNumber"]):p["net"] for p in pads}==nets,"pad connectivity")
    pin_map=[{k:p[k] for k in ("pinNumber","x","y")} for p in sch["pins"]]
    pad_map=[{k:v for k,v in p.items() if k not in ("primitiveId","componentId")} for p in pads]
    return canon(dict(device=local(part), attributes=local({k:v for k,v in attrs.items() if k!="uniqueId"}),
                      value=sch["value"], part=sch["componentName"], footprint=sch["footprint"],
                      sch=[sch["x"],sch["y"],sch["rotation"]%360,sch["mirror"]],
                      pcb=[pcb["x"],pcb["y"],pcb["rotation"]%360,pcb["layer"]],
                      pins=pin_map,pads=pad_map,nets=nets))


def qualify(original,other,refs):
    protect(original,other,refs)
    need(canon(original["sch"]["netlist"]["nets"])==canon(other["sch"]["netlist"]["nets"]),
         "whole schematic connectivity")
    need(canon(drc(original))==canon(drc(other)),"native DRC changed")
    # ERC primitives may be regenerated with a new internal identifier.
    def erc_issues(s):
        i={c["primitiveId"]:c["designator"] for c in s["sch"]["components"] if c["designator"] in refs}
        return Counter((v["type"],v["rule"],i.get(p["primitiveId"],p["primitiveId"]))
                       for v in s["erc"]["violations"] for p in v["primitives"])
    need(checks(other)[1]<=checks(original)[1] and not (erc_issues(other)-erc_issues(original)),
         "new ERC violations")
    for ref in refs:
        need(terminals(original,ref)==terminals(other,ref),"terminal drift "+ref)


def match_missing(source,state,refs):
    protect(source,state,refs)
    for side in ("sch","pcb"):
        rows=state[side]["components"]
        need(not any(t["designator"] in refs for t in rows),"component persisted")
        need(len(source[side]["components"])==len(rows)+len(refs),"component delta")
    need(len(state["pcb"]["pads"])+2*len(refs)==len(source["pcb"]["pads"]),"pad delta")
    need(not any(x["designator"] in refs for x in state["sch"]["netlist"]["rows"]),"net entry persisted")


def same_fault(a,b):
    protect(a,b,set())
    need(canon(a["sch"]["netlist"]["nets"])==canon(b["sch"]["netlist"]["nets"]),"netlist changed")
    need(canon(drc(a))==canon(drc(b)) and canon(a["erc"]["violations"])==canon(b["erc"]["violations"]),
         "fault reports changed")


def assess(job,trial):
    source=load(job/"fixture.json")
    original=load(job/"injection.json")
    confirmed=load(job/"confirmed.json")
    clean=original["original"]
    refs=set(source["refs"])
    need(refs and source["sessionClosed"],"no trial")
    cli=native.LcedaCli(tmp=trial/"cli")
    data,archive=native.source(cli,INDEX)
    need(archive==source["archive"] and native.sha(data)==source["original"],"archive changed")
    read_copy(job,source["input"])
    read_copy(job,source["confirmed"])
    for state in (original["missing"],confirmed):
        match_missing(clean,state,refs)
    same_fault(original["missing"],confirmed)
    manifest=load(trial/"manifest.json")
    need(manifest==parts_list(clean),"reference drift")
    plan=infer(manifest,confirmed)
    need(plan==load(trial/"plan.json") and {p["ref"] for p in plan}==refs,"wrong plan")
    result=load(trial/"result.json")
    again=load(trial/"reopened.json")
    receipt=load(trial/"receipt.json")
    read_copy(trial,receipt["file"])
    if receipt.get("parent") or result.get("parent"):
        need(result.get("parent")==receipt.get("parent"),"unverified precursor")
        parent=native.isolate(job/directory(receipt["parent"]).name)
        parent_receipt=load(parent/"receipt.json")
        read_copy(parent,parent_receipt["file"])
        need(parent_receipt["file"]["sha"]==receipt["initial"] and
             load(parent/"plan.json")==plan,"wrong local attempt")
        history=load(parent/"result.json")
        need(not history.get("failure") and
             all(result[k]==history[k] for k in ("created","placed")),"creation record drift")
    need(all(receipt[x] for x in ("sessionsClosed","inputUnchanged","archiveUnchanged")),"receipt")
    stages=[clean,original["missing"],confirmed,result["after"],again]
    rejected=[]
    for state in stages[-2:]:
        try:
            qualify(clean,state,refs)
        except (KeyError,ValueError) as exc:
            rejected.append(str(exc))
    if result.get("failure") or set(result["created"])!=refs or set(result["placed"])!=refs:
        rejected.append("incomplete editor operation")
    if not rejected:
        # The canvas emits 270 degrees and the saved project emits -90.
        # qualify() checked canonical rotations and all targets at both stages.
        for ref in refs:
            for side in ("sch","pcb"):
                placed=tagged(result["after"][side]["components"],ref)
                saved=tagged(again[side]["components"],ref)
                need(placed["primitiveId"]==saved["primitiveId"],"target re-ID after reopening")
            need(tagged(result["after"]["attrs"],ref)["uniqueId"]==
                 tagged(again["attrs"],ref)["uniqueId"],"target link changed")
    summary=dict(accepted=not rejected,reasons=sorted(set(rejected)),
                 targetCount=len(refs), bomRows=len(manifest),
                 created=len(result["created"]),placed=len(result["placed"]),
                 schematic=[len(s["sch"]["components"]) for s in stages],
                 board=[len(s["pcb"]["components"]) for s in stages],
                 pads=[len(s["pcb"]["pads"]) for s in stages],
                 drc=[checks(s)[0] for s in stages],erc=[checks(s)[1] for s in stages],
                 archiveUnchanged=True,damagedUnchanged=True,sessionsClosed=True,releaseReady=False)
    recovery=trial/"recovered.json"
    if recovery.exists():
        need(rejected,"unexpected rollback")
        evidence=load(recovery)
        read_copy(trial,evidence["file"])
        same_fault(confirmed,evidence["state"])
        need(evidence["shaBeforeOpen"]==source["input"]["sha"] and evidence["sessionsClosed"],
             "incomplete recovery evidence")
        summary["recoveryConfirmed"]=True
    return summary


def recover(job,trial):
    need(not assess(job,trial)["accepted"],"accepted attempt")
    need(not (trial/"recovered.json").exists(),"already checked")
    source=load(job/"fixture.json")
    data=read_copy(job,source["input"])
    path=clone(trial,data)
    before=checked(path)
    need(before["sha"]==source["input"]["sha"],"fault recovery copy")
    cli=native.LcedaCli(tmp=trial/"cli")
    with editor(cli,path) as call:
        recovered=call("recover",COMMON+"return await state();")
    same_fault(load(job/"confirmed.json"),recovered)
    save(trial/"recovered.json",dict(shaBeforeOpen=before["sha"],file=checked(path),
                                     state=recovered,sessionsClosed=True))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("job")
    p.add_argument("trial")
    p.add_argument("--recover",action="store_true")
    args=p.parse_args()
    job=directory(args.job)
    trial=native.isolate(job/directory(args.trial).name)
    if args.recover:
        recover(job,trial)
    print(json.dumps(assess(job,trial)))
