"""Itemized, file-based arbitration. Does not read labels, other cases or original designs."""
import re
from arb_inputs import analyze
from geo_rebuild import quantity
from counter import label,projection
from field_facts import structural
import chain
import unseen


def facts_for(ref,part,parts,facts,wide):
    kind=ref[0]
    a,b=(quantity(part[k],kind) for k in ("sch","pcb"))
    fixed=label(kind,part["library"])
    info,twin,mode,bank=projection(facts,parts,ref)
    span=wide.get(ref,{}).get("interval",[])
    inside=bool(a and span and span[0]<=a<=span[1])
    return dict(agrees=bool(a is not None and a==b),
        connected=bool(not part["ambiguous"] and all(net and values==[net] for net,values in part["pads"].values())),
        role=info["role"],fixed=bool(fixed and fixed==a),
        conflicts=bool(fixed and fixed!=a),paired=bool(twin and twin==a),
        asymmetric=bool(twin and a and twin!=a),typical=bool(mode and mode==a),
        credible=inside,interval=span,value=float(a) if a is not None else None)


def arbitrate(data,stage,screen,reply,raw,reason):
    """Never waive an unsafe input, open branch, unresolved geometry or range conflict."""
    facts,parts,doc=analyze(data)
    record=[]
    def log(site,clear,why,**evidence):
        record.append(dict(site=site,cleared=bool(clear),reason=why,evidence=evidence))
    if not chain.valid(reply) or type(reply.get("uncertain")) is not bool:
        log("response",False,"invalid review")
        return False,"invalid review",record
    verified=stage.get("attest",{}).get("ok",False) and not stage["pending"] and all(
        x["ok"] and not x["rolledBack"] for x in stage["checks"])
    flagged=unseen.scan(data)
    if not verified or screen["unsafe"] or screen["uncertainSlot"] or any(x["block"] for x in flagged):
        log("file",False,"file or vacancy veto",verified=verified,flags=len(flagged))
    for s in stage["outside"]:
        log("range:"+s,False,"changed branch outside inferred range")
    for s in sorted(set(structural(parts))|set(screen["local"])):
        log(s,False,"unresolved cross-domain evidence")
    evidence={r:facts_for(r,p,parts,facts,stage["wide"]) for r,p in sorted(parts.items())}
    for ref,row in evidence.items():
        if not row["connected"] or not row["agrees"]:
            log("check:"+ref,False,"branch not independently measurable",**row)
    for item in reply["alerts"]:
        typ,ref,pad=item["kind"],item["ref"],item["pad"]
        name=typ+":"+ref+("."+pad if pad else "")
        e=evidence.get(ref)
        if typ=="lost" or e is None:
            log(name,False,"unresolved inventory objection")
        elif typ=="open":
            observed=parts[ref]["pads"].get(pad)
            log(name,bool(observed and observed[0] and observed[1]==[observed[0]]),
                "read back exact intended pad and net",connected=e["connected"])
        elif typ=="value":
            log(name,e["agrees"] and not e["conflicts"],"equal normalized values on disk",**e)
        else:
            # The same marking in both XML documents cannot by itself
            # refute an objection about a shared error.
            corroborated=e["fixed"] or e["paired"] or (e["typical"] and e["credible"])
            log(name,e["agrees"] and e["connected"] and not e["conflicts"] and
                not e["asymmetric"] and corroborated,
                "independent rating or matched electrical branch" if corroborated else
                "shared rating not independently established",**e)
    if reply["uncertain"]:
        # A non-localized reservation requires an all-branch audit. Do
        # not treat the absence of a localized alert as a clean result.
        unsupported=[r for r,v in evidence.items() if not (
            v["fixed"] or v["paired"] or (v["credible"] and
                (v["role"]!="unknown" or v["typical"])))]
        adverse=[r for r,v in evidence.items() if v["conflicts"] or v["asymmetric"]]
        limits=all(x["complete"] and not x["violation"] for x in stage.get("operating",[]))
        allowed=bool(evidence and not unsupported and not adverse and limits)
        log("uncertain",allowed,"all-branch support" if allowed else "incomplete independent support",
            covered=len(evidence)-len(unsupported),total=len(evidence),unresolved=unsupported,
            conflicts=adverse,operating=limits)
    if any(not x["cleared"] for x in record):
        return False,"electrical veto",record
    if raw:
        return True,reason,record
    if not record:
        return False,"unexplained veto",record
    return True,"objections cleared",record
