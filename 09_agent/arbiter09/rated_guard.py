"""Development follow-up. Read-only gate, using damaged input and candidate only."""
from fractions import Fraction
import re
from arb_inputs import analyze
from arbitrate import arbitrate
from counter import label
from geo_rebuild import quantity

NUM=r"(?:\d+(?:\.\d+)?|\.\d+)"


def rated(text,kind):
    """Return (nominal, V or W rating, literal style). Never synthesize a missing rating."""
    q=quantity(text,kind)
    if q is not None:
        return q,None,"bare"
    if not isinstance(text,str) or len(text)>48 or kind not in ("C","R"):
        return None
    t=text.strip()
    if kind=="R" and "/" in t:
        # A standalone fraction such as 1/4W is a rating, not a resistance.
        return None
    suffix="V" if kind=="C" else "W"
    match=re.fullmatch(r"(.+?)(?:\s*[,/]\s*|\s+)("+NUM+")"+suffix,t,re.I)
    if match:
        q=quantity(match[1],kind)
        limit=Fraction(match[2])
        if q is not None and limit>0:
            return q,limit,"suffix"
    if kind=="C":
        match=re.fullmatch(r"("+NUM+")/("+NUM+r")V([uµμnp]F)",t,re.I)
        if match:
            q=quantity(match[1]+match[3],kind)
            limit=Fraction(match[2])
            if q and limit>0:
                # A legacy notation. Use only to confirm identical, untouched strings.
                return q,limit,"interleaved"
    return None


def unchanged(before,after,evidence):
    if not before or before!=after or not evidence.get("connected") or after["ambiguous"]:
        return False
    if after["sch"]!=after["pcb"]:
        return False
    kind=after["kind"]
    value=rated(after["sch"],kind)
    marked=label(kind,after["library"])
    return bool(value and value[1] and (not marked or marked==value[0]))


def nets(p):
    return frozenset(pair[0] for pair in p["pads"].values())


def reset_review(facts,parts):
    """Check for an external DC return. Never infer the internal bias of an undocumented IC."""
    rails=re.compile(r"^(?:GND|VSS|VCC|VDD|\+?\d+(?:[.]\d+)?V\d*)$",re.I)
    pin=re.compile(r"^(?:N?RST|N?RESET)(?:$|[/_#])",re.I)
    suspects=set()
    buttons=[]
    for device,_,pins in facts["devices"]:
        if re.search("SWITCH|BUTTON|TACT",device,re.I):
            links=frozenset(n for _,n in pins)
            if len(links)==2 and any(rails.fullmatch(n) for n in links):
                buttons.append(links)
        else:
            suspects.update(n for terminal,n in pins if pin.match(terminal))
    unresolved=[]
    for pair in buttons:
        for signal in sorted(suspects & pair):
            if not any(p["kind"]=="C" and nets(p)==pair for p in parts.values()):
                continue
            if any(p["kind"]=="R" and signal in nets(p) for p in parts.values()):
                continue
            unresolved.append("reset bias unconfirmed:"+signal)
    return sorted(set(unresolved))


def residual(facts,parts,wide):
    reasons=reset_review(facts,parts)
    for ref,p in parts.items():
        info=wide.get(ref,{})
        if not info.get("extreme"):
            continue
        kr=p["kind"]
        value=rated(p["sch"],kr)
        if not value or value[1] is not None:
            continue
        if kr=="R" and info["role"] in ("pullup","pulldown","i2c_pullup"):
            # Extreme low resistance on a weak-bias hypothesis is a reason to
            # review its role, not sufficient evidence to replace it.
            if value[0]*10<info["interval"][0] and not info["fixedMatch"]:
                reasons.append("low impedance bias:"+ref)
        if kr=="C":
            group=[v for k,v in parts.items() if k!=ref and v["kind"]=="C" and
                   v["pkg"]==p["pkg"] and v["library"]==p["library"] and nets(v)==nets(p)]
            if any((x:=rated(v["sch"],kr)) and x[1] is not None for v in group):
                reasons.append("parallel voltage rating unresolved:"+ref)
    return reasons


def reconsider(damaged, candidate, stage, screen, reply, raw, reason):
    initial,_,items=arbitrate(candidate,stage,screen,reply,raw,reason)
    facts,after,_=analyze(candidate)
    before=analyze(damaged)[1]
    warnings=residual(facts,after,stage["wide"])
    cleared=[]
    for item in items:
        if item["cleared"]:
            continue
        tag,_,ref=item["site"].partition(":")
        if (tag=="check" and ref in after and ref not in stage["touched"] and
                unchanged(before.get(ref),after[ref],item["evidence"])):
            cleared.append(ref)
        else:
            warnings.append(item["site"])
    if reply and reply.get("uncertain"):
        verified={x["ref"] for x in stage.get("operating",[]) if x["constrained"] and
                  x["complete"] and not x["violation"]}
        if not stage["touched"] or set(stage["touched"])-verified:
            warnings.append("uncertainty without constrained measurement")
    permit=(initial or (raw and bool(cleared))) and not warnings
    return dict(prior=initial,permit=bool(permit),cleared=sorted(cleared),review=warnings)
