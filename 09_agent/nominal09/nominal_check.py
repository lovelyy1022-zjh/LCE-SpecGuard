"""Build independent nominal expectations before comparing either displayed marking."""
from collections import Counter
from nominal_inputs import analyze,check
from catalogue import fitted
from cycle import ref
import counter
import masked_residual as masked
import device_limits as dl
import order_release
import independent_scan as census
import view_order


def infer(devices,parts,r,channels):
    """Both markings, target attributes and target library text are excluded here."""
    p=parts[r]
    masked_part={k:p[k] for k in ("kind","pads","pkg","ambiguous")}
    masked_part.update(sch="",pcb="",library="")
    group=dict(parts)
    group[r]=masked_part
    facts=dict(devices=devices)
    info,twin,mode,_=counter.projection(facts,group,r)
    constraints=list(masked.channels(facts,group,r,masked_part))
    fixed={float(x["nominal"]) for x in dl.rules(facts,group,r,p["kind"],sorted(dl.wires(p)))
           if x.get("supported") and x.get("nominal")}
    # Compare decouplers on this exact rail, dielectric footprint and operating domain.
    # A repeated bank is context only. A mixture of sizes/values cannot settle a target.
    rail_votes=[]
    if p["kind"]=="C" and info["role"]=="decoupling":
        for other,part in group.items():
            if (other!=r and part["kind"]=="C" and part["pkg"]==p["pkg"] and
                    dl.wires(part)==dl.wires(masked_part) and dl.value(part)):
                rail_votes.append(dl.value(part))
    soft=set(float(v) for v in [twin,mode,channels.get(r)] if v)
    if len(rail_votes)>=3 and len(set(rail_votes))==1:
        soft.add(rail_votes[0])
    soft.update(float(q) for _,q,_ in constraints if q)
    return info["role"],sorted(fixed),sorted(soft)


def compare(p,role,sources,peers,unsafe):
    q=dl.value(p)
    exact=set(sources.values())
    expected=next(iter(exact)) if len(exact)==1 else None
    if unsafe or q is None:
        state="unreadable"
    elif len(exact)>1:
        state="conflict"
    elif expected is not None:
        state="match" if expected==q else "mismatch"
    elif len(peers)==1 and q==peers[0]:
        state="corroborated"
    elif peers and q not in peers and all(not q or max(q/v,v/q)>=4 for v in peers if v):
        state="outlier"
    else:
        state="unknown"
    return dict(role=role,state=state,q=q,expected=expected,peers=peers,evidence=sources)


def inspect(pair):
    facts,parts,doc=analyze(pair)
    disputed=dl.disputed(doc)
    channels=census.neighbors(facts,parts)
    orders=fitted.inspect(pair)
    options=order_release.selection(pair)
    catalogue=view_order.inspect(pair)
    rows={}
    for r,p in sorted(parts.items()):
        role,models,peers=infer(facts["devices"],parts,r,channels)
        independent={"device"+str(i):q for i,q in enumerate(models)}
        explicit=counter.label(p["kind"],p["library"])
        if explicit and explicit>0:
            independent["library"]=float(explicit)
        if r in orders:
            independent["fitted"]=float(orders[r]["q"])
        if r in options:
            independent["selection"]=float(options[r])
        if r in catalogue and catalogue[r].get("q"):
            independent["code"]=float(catalogue[r]["q"])
        row=compare(p,role,independent,peers,bool(dl.wires(p)&disputed))
        row["supported"]=bool(r in orders and (orders[r]["selected"] or
            ("library" in independent and independent["library"]==independent["fitted"])))
        rows[r]=row
    alarms=["common:"+r for r,x in rows.items() if x["state"]=="mismatch" or
            (x["state"]=="outlier" and r in channels and len(x["peers"])==1)]
    watch=["common:"+r for r,x in rows.items() if x["state"] in ("outlier","conflict") and "common:"+r not in alarms]
    return dict(rows=rows,alarms=alarms,watch=watch)


def unchanged(before,after,ops):
    touched={ref(s) for s in ops}
    unchanged=set(before["rows"])-touched
    check(unchanged==set(after["rows"])-touched,"unselected inventory changed")
    statuses={}
    holds=set()
    for r in sorted(unchanged):
        a,b=before["rows"][r],after["rows"][r]
        if a["q"]!=b["q"] or a["evidence"]!=b["evidence"]:
            holds.add("unchanged evidence drift")
        statuses[r]=b["state"]
        if b["state"] in ("conflict","mismatch","outlier","unreadable"):
            holds.add("untouched nominal "+b["state"])
    for r in touched:
        if r not in after["rows"] or after["rows"][r]["state"] in ("conflict","mismatch"):
            holds.add("modified nominal conflict")
    # A common-mode fault can sit on an entirely different network. No exact or
    # topology support anywhere outside the edits means the board is not certified.
    if unchanged and not set(statuses.values())&{"match","corroborated"}:
        holds.add("no independent nominal support")
    counts=dict(Counter(statuses.values()))
    return dict(counts=counts,states=statuses,holds=sorted(holds),
                complete=all(s=="match" for s in statuses.values()))
