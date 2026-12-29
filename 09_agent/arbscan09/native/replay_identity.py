"""Separate cross-domain identity proof for each cold and in-session view."""
from collections import defaultdict
from copy import deepcopy
import json

from replay_capture import need,seal,bom
from dual_grade import tagged,own,local
from pair_policy import confirm,expected_state,reverse
from loop_gate import same_readback,stable,checks


def index(items,field):
    ids=[x[field] for x in items]
    need(all(ids) and len(ids)==len(set(ids)),"missing or duplicate identity")
    return {x[field]:x for x in items}


def quarantine(state,ref,rows,body):
    """A missing PCB ID stays unbound, read-only and visible to the caller."""
    sch=tagged(state["sch"]["components"],ref)
    attr=tagged(state["attrs"],ref)
    signal={str(x["pinNumber"]):x["net"] or "" for x in rows}
    pads=own(state["pcb"],body)
    def wiring(items):
        return {str(p["padNumber"]):p.get("net") or "" for p in items}
    need(len(signal)==len(rows)==len(pads)==len(body["pads"]) and len(rows)>=2
         and signal==wiring(pads)==wiring(body["pads"]),"unbound physical pins")
    need(sch["primitiveId"] and body["primitiveId"] and sch["uniqueId"]
         and attr["device"]["uuid"] and attr["footprint"]["uuid"]
         and body["footprint"]==attr["footprint"]["name"],"weak identity")
    # Capture both original device codes separately. Do not infer that two
    # different codes designate the same part, even when all pins line up.
    return seal(local([body,sch,tagged(state["sc"],ref),dict(attr,uniqueId=""),
                       sorted(rows,key=lambda r:str(r["pinNumber"]))]))


def check_ids(state,unbound,*,warm):
    need("\ufffd" not in json.dumps(state,ensure_ascii=False),"garbled snapshot")
    attrs=index(state["attrs"],"designator")
    bodies=index(state["pcb"]["components"],"designator")
    need(attrs.keys()==bodies.keys(),"PCB component mismatch")
    index(bodies.values(),"primitiveId")
    symbols=index(state["sch"]["components"],"designator")
    index(symbols.values(),"primitiveId")
    groups=defaultdict(list)
    for row in state["sch"]["netlist"]["rows"]:
        groups[row["designator"]].append(row)
    sch_ids={}
    seen=set()
    signatures={}
    aliases=[]
    for ref,attr in attrs.items():
        rows=groups[ref]
        ids={p["uniqueId"] for p in rows}
        need(len(ids)==1,"ambiguous netlist identity")
        sid=next(iter(ids))
        need(sid and sid not in sch_ids,"reused schematic identity")
        sch_ids[sid]=ref
        if ref in symbols:
            need(symbols[ref]["uniqueId"]==sid,"schematic/netlist conflict")
        raw=attr["uniqueId"]
        need(type(raw) is str,"invalid PCB identity")
        if raw:
            need(raw not in seen,"duplicate PCB identity")
            seen.add(raw)
        if ref in unbound:
            need(raw=="" or (warm and raw=="UNIQUE"+ref),"unexpected ID transition")
            if raw:
                aliases.append(ref)
            signatures[ref]=quarantine(state,ref,rows,bodies[ref])
        else:
            need(raw and raw==sid,"opposing identities")
    need(not any("UNIQUE"+r in {p["uniqueId"] for g in groups.values() for p in g}
                 for r in unbound),"alias collides with netlist")
    need(set(signatures)==set(unbound),"quarantined component missing")
    return signatures,aliases


def bind(cold,ops):
    unbound={a["designator"] for a in cold["attrs"] if a["uniqueId"]==""}
    signatures,_=check_ids(cold,unbound,warm=False)
    need(not any(x["ref"] in unbound for x in ops),"unbound target")
    return signatures


def align(cold,state,ops,*,warm):
    signatures=bind(cold,ops)
    current,aliases=check_ids(state,signatures,warm=warm)
    need(signatures==current,"changed quarantined device")
    view=deepcopy(state)
    for r in aliases:
        tagged(view["attrs"],r)["uniqueId"]=""
    return view,aliases


def compare(cold,observed,ops,*,warm=False):
    view,aliases=align(cold,observed,ops,warm=warm)
    same_readback(cold,view)
    return aliases


def verify(cold,raw_before,raw_after,opened,ops,is_bom):
    touched=compare(cold,raw_before,ops,warm=True)
    post,drift=align(cold,raw_after,ops,warm=True)
    final,unexpected=align(cold,opened,ops,warm=False)
    need(not unexpected,"changed persisted ID")
    target=bom.expected(cold,ops) if is_bom else expected_state(cold,ops)
    stable(target,post)
    stable(target,final)
    same_readback(post,final)
    if is_bom:
        need(all(a<=b for a,b in zip(checks(final),checks(cold))),"new violations")
    else:
        pending=confirm(cold,final,ops)
        need(not any(pending[k] for k in ("ready","held","objections")),"residual")
        reverse(final,ops)
    return dict(unbound=len(bind(cold,ops)),warmBefore=len(touched),
                warmAfter=len(drift),coldAliases=0,untouched=True)
