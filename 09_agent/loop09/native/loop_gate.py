"""Locate individual PCB net errors using only reopened circuit data."""
from collections import Counter,defaultdict
from copy import deepcopy

from loop_inject import need
from dual_grade import tagged,own,checks,protect,canon,drc
from role_grade import nets


def by_ref(items):
    out=defaultdict(list)
    for item in items:
        if item.get("designator"):
            out[item["designator"]].append(item)
    return out


def scan(state):
    """Never propose edits based on position, ordinal, or shared footprint alone."""
    pcb=state["pcb"]
    netlist=state["sch"]["netlist"]
    rows=by_ref(netlist["rows"])
    devices=by_ref(state["attrs"])
    bodies=by_ref(pcb["components"])
    routed={line["net"] for line in pcb["lines"] if line.get("net")}
    counts=Counter(p["net"] for p in pcb["pads"] if p.get("net"))
    signals=set(pcb["netNames"])
    actions=[]
    blocked=0
    linked=0
    for ref,bs in bodies.items():
        if len(bs)!=1 or len(devices[ref])!=1 or len(rows[ref])<2:
            continue
        uid=devices[ref][0].get("uniqueId")
        if not uid or any(row["uniqueId"]!=uid for row in rows[ref]):
            continue
        body=bs[0]
        pads=own(pcb,body)
        local=body["pads"]
        def index(entries,key):
            return {str(x[key]):x.get("net") or "" for x in entries}
        board=index(pads,"padNumber")
        schematic=index(rows[ref],"pinNumber")
        if len(pads)!=len(board) or len(local)!=len(pads) or index(local,"padNumber")!=board:
            continue
        if len(rows[ref])!=len(schematic):
            continue
        expected={pin:net for pin,net in schematic.items() if net and pin in board}
        linked+=len(expected)
        changed=[pin for pin,net in expected.items() if board[pin]!=net]
        if not changed:
            continue
        if len(changed)!=1 or len(expected)<2:
            blocked+=len(changed)
            continue
        pin=changed[0]
        target=expected[pin]
        if target not in signals or not (counts[target] or target in routed):
            blocked+=1
            continue
        actions.append(dict(ref=ref,pin=pin,old=board[pin],new=target))
    actions.sort(key=lambda a:(not a["old"],a["ref"],a["pin"]))
    return dict(actions=actions,blocked=blocked,linked=linked)


def project(state,action,detach=False):
    """Build an exact expected visible snapshot without touching the native copy."""
    desired=deepcopy(state)
    ref=action["ref"]
    pcb=desired["pcb"]
    component=tagged(pcb["components"],ref)
    for group,empty in [(component["pads"],None),(own(pcb,component),"")]:
        pad,=[p for p in group if str(p["padNumber"])==action["pin"]]
        need((pad.get("net") or "")==action["old"],"stale pad state")
        need(action["new"] or detach,"missing net")
        pad["net"]=action["new"] or empty
    return desired


def objections(state,report):
    """Freeze unresolved many-pad aliases, never edit them or their two networks."""
    need(scan(state)==report and report["blocked"]>0,"no objection to isolate")
    occupied={x["ref"] for x in report["actions"]}
    signals={x[k] for x in report["actions"] for k in ("old","new") if x[k]}
    rows=by_ref(state["sch"]["netlist"]["rows"])
    group=[]
    for body in state["pcb"]["components"]:
        ref=body["designator"]
        if not ref or not rows[ref] or ref in occupied:
            continue
        uid=tagged(state["attrs"],ref).get("uniqueId")
        if not uid or any(r["uniqueId"]!=uid for r in rows[ref]):
            continue
        pads=own(state["pcb"],body)
        mapping={str(p["padNumber"]):p["net"] for p in pads}
        expected={str(p["pinNumber"]):p["net"] for p in rows[ref]}
        if len(mapping)!=len(pads) or len(expected)!=len(rows[ref]):
            continue
        bad=[(ref,pin,net,mapping[pin]) for pin,net in expected.items()
             if net and pin in mapping and mapping[pin]!=net]
        if not bad:
            continue
        need(len(bad)>=2 and len({(p[2],p[3]) for p in bad})==1 and all(p[3] for p in bad),
             "not a repeated alias")
        need(not (signals & {bad[0][2],bad[0][3]}),"shares an unresolved net")
        group.extend(bad)
    need(len(group)==report["blocked"],"incomplete isolation")
    return sorted(group)


def stable(expected,other):
    protect(expected,other,set())
    need(nets(expected)==nets(other),"netlist drift")
    need(canon(expected["sch"]["netlist"]["rows"])==canon(other["sch"]["netlist"]["rows"]),
         "changed pin records")


def same_readback(before,after):
    """Only the displayed location of a no-connection marker may be rounded.
    Geometry of every actual object and all identifying diagnostic fields stay strict.
    """
    stable(before,after)
    need(checks(before)==checks(after),"changed violation counts")
    need(canon(before["erc"]["violations"])==canon(after["erc"]["violations"]),"ERC drift")
    def issues(s):
        rows=deepcopy(drc(s))
        for v in rows:
            if v["errorType"]=="No Connection" and v.get("obj1") and v.get("position"):
                for key in ("x","y"):
                    v["position"][key]=round(v["position"][key],1)
        return canon(rows)
    need(issues(before)==issues(after),"DRC object or rule drift")
    return canon(drc(before))!=canon(drc(after))


def confirm(before,after,action):
    """Second check uses the schematic reverse net index and original PCB pad objects."""
    stable(project(before,action),after)
    pin=action["pin"]
    ref=action["ref"]
    pins=after["sch"]["netlist"]["nets"]
    names=[name for name,items in pins.items() for p in items
           if p["designator"]==ref and str(p["pinNumber"])==pin]
    need(names==[action["new"]],"reverse net disagrees")
    b=tagged(after["pcb"]["components"],ref)
    pad,=[x for x in own(after["pcb"],b) if str(x["padNumber"])==pin]
    need(pad["net"]==names[0],"wrong pad")
    prior=scan(before)
    later=scan(after)
    need(prior["actions"] and prior["actions"][0]==action and
         later["actions"]==prior["actions"][1:] and prior["blocked"]==later["blocked"],
         "unexpected residual set")
    need(all(a<=b for a,b in zip(checks(after),checks(before))),"extra DRC/ERC")
    return later
