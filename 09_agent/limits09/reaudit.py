"""Independent reader: re-index the candidate XML, compare untouched objects and re-test every branch."""
from xml.etree import ElementTree as ET
from limit_inputs import analyze
from arbitrate import arbitrate
from rated_guard import rated, reconsider, residual
from field_facts import structural
from counter import label
import vacancy
import parameter


def inspect_input(data,wide):
    """No earlier alarm list, proposed patch, injection list or original project required."""
    facts,parts,doc=analyze(data)
    flags=vacancy.scan(data)
    sites=set(structural(parts))
    for item in flags:
        if item["ref"] and item["alarm"]:
            sites.add("lost:"+item["ref"])
    cautions=residual(facts,parts,wide)
    for line in cautions:
        why,_,ref=line.partition(":")
        if why in ("low impedance bias","parallel voltage rating unresolved") and ref in parts:
            sites.add("common:"+ref)
    profiles=parameter.all_profiles(facts,parts,{})
    for ref,p in parts.items():
        q=rated(p["sch"],ref[0])
        if not q or q!=rated(p["pcb"],ref[0]) or p["ambiguous"]:
            continue
        rated_part=label(ref[0],p["library"])
        mark=wide.get(ref,{})
        if profiles[ref]["violation"] or (rated_part and q[0] and rated_part!=q[0] and
                max(q[0],rated_part)>=4*min(q[0],rated_part) and mark.get("outside")):
            sites.add("common:"+ref)
    return dict(sites=sorted(sites),vacancies=sum(x["block"] for x in flags),
                cautions=[c.split(":")[0] for c in cautions])


def fingerprint(data,edits):
    """Allow only the declared value cells, newly-added inventory and selected contact edges."""
    extra={s[5:] for s in edits if s.startswith("lost:")}
    contacts={tuple(s[5:].split(".",1)) for s in edits if s.startswith("open:")}
    common={s[7:] for s in edits if s.startswith("common:")}
    pcb={s[6:] for s in edits if s.startswith("value:")}|common
    def retain(x,domain):
        ref=x.get("name")
        if ((x.tag in ("part","element") and ref in extra) or
            (x.tag in ("pinref","instance") and x.get("part") in extra) or
            (x.tag=="contactref" and (x.get("element") in extra or
              (x.get("element"),x.get("pad")) in contacts))):
            return None
        row=dict(x.attrib)
        if (x.tag=="part" and ref in common) or (x.tag=="element" and ref in pcb):
            row.pop("value",None)
        return (x.tag,tuple(sorted(row.items())),(x.text or "").strip(),
                tuple(item for child in x if (item:=retain(child,domain)) is not None))
    return [retain(ET.fromstring(data[k]),k) for k in ("sch","brd")]


def verify_delta(before,after,edits):
    reasons=[]
    if not edits or len(edits)!=len(set(edits)):
        return ["invalid edit inventory"]
    if fingerprint(before,edits)!=fingerprint(after,edits):
        reasons.append("collateral XML drift")
    _,prev,_=analyze(before)
    _,parts,doc=analyze(after)
    expected=set(prev)|{x.split(":",1)[1] for x in edits if x.startswith("lost:")}
    if set(parts)!=expected:
        reasons.append("unexpected inventory")
    for action in edits:
        op,branch=action.split(":",1)
        ref,_,pad=branch.partition(".")
        p=parts.get(ref)
        if p is None or p["ambiguous"] or (ref not in prev)!=(op=="lost"):
            reasons.append("branch identity")
            continue
        if op not in ("lost","value","common","open"):
            reasons.append("unknown operation")
        if op=="open" and pad not in p["pads"]:
            reasons.append("missing pad")
        a,b=(rated(p[k],ref[0]) for k in ("sch","pcb"))
        if not a or a!=b:
            reasons.append("value or rating unresolved")
        for pin,(net,names) in p["pads"].items():
            if not net or names!=[net]:
                reasons.append("expected vs actual net")
        if op=="lost":
            for domain,tag in (("sch","part"),("brd","element")):
                if sum(x.get("name")==ref for x in doc[domain].iter(tag))!=1:
                    reasons.append("ambiguous insertion")
    return sorted(set(reasons))


def decide(mode,damaged,after,stage,screen,reply,raw,reason):
    frozen,why,items=arbitrate(after,stage,screen,reply,raw,reason)
    patch=reconsider(damaged,after,stage,screen,reply,raw,reason)
    extra=dict(patched=patch["permit"],cleared=patch["cleared"],
               stops=[s.split(":")[0] for s in patch["review"]],veto=[])
    if mode=="old":
        return frozen,why,items,extra
    ops=[x["site"] for x in stage["checks"] if x["ok"] and not x["rolledBack"]]
    extra["veto"]=verify_delta(damaged,after,ops)
    # Read again after all edits. Do not reuse the original observed deviations.
    facts,parts,_=analyze(after)
    fresh={}
    for r,p in parts.items():
        flags=stage["wide"].get(r,{})
        val=rated(p["sch"],r[0])
        span=flags.get("interval")
        pref=flags.get("estimate")
        if not (val and val[0] and span and pref):
            continue
        q=float(val[0])
        outside=not span[0]<=q<=span[1]
        fresh[r]=dict(outside=outside,interval=span,role=flags["role"],
            fixedMatch=label(r[0],p["library"])==val[0],
            extreme=bool(outside and max(q/pref,pref/q)>=10 and (q*2<span[0] or q>2*span[1])))
    audit=inspect_input(after,fresh)
    extra["after"]=audit
    if audit["vacancies"]:
        extra["veto"].append("vacancy after write")
    if audit["sites"]:
        extra["veto"].append("remaining branch evidence")
    if audit["cautions"]:
        extra["veto"].append("unresolved operating condition")
    for item in items:
        if item["site"] in {"check:"+r for r in patch["cleared"]}:
            item.update(cleared=True,reason="unchanged rated marking and connectivity")
    for err in extra["veto"]:
        items.append(dict(site="independent",reason=err,cleared=False,evidence={}))
    passed=bool(patch["permit"] and not extra["veto"])
    return passed,("passed independent review" if passed else "residual or gate veto"),items,extra
