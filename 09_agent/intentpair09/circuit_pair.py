"""Finite joint search over pin duties, peer relations, measured values and nominal bounds."""
from collections import defaultdict
from fractions import Fraction
import re
from pair_inputs import analyze
import device_limits as dl
import parameter
from counter import label


def channels(facts,parts,ref,p):
    """Describe constraints without looking at the target value."""
    nets=dl.wires(p)
    if len(nets)!=2 or not dl.joined(p):
        return
    for mode in dl.rules(facts,parts,ref,p["kind"],sorted(nets)):
        val=next((mode.get(k) for k in ("nominal","mateOhms","hypothesis","recommendation")
                  if mode.get(k)),None)
        if val:
            yield (mode["mode"],float(val),bool(mode["supported"]))
    if p["kind"]!="R":
        return
    for _,_,pins in facts["devices"]:
        for expr,role in ((r"A[0-2]","address bias"),(r"D[0-7]","data bus bias"),
                          (r"(?:IN|OUT)\d+","channel bias")):
            bank={net for pin,net in pins if net and re.fullmatch(expr,pin.upper())}
            if len(bank)<3 or len(bank&nets)!=1:
                continue
            rail,=nets-bank
            if not (dl.power(rail) or dl.ground(rail) or rail in ("VDD","VCC")):
                continue
            readings=[]
            for peer in sorted(bank-nets):
                found=[t for r,t in parts.items() if r!=ref and t["kind"]=="R"
                       and dl.wires(t)=={rail,peer} and t["pkg"]==p["pkg"]]
                if len(found)!=1 or not dl.value(found[0]):
                    break
                readings.append(dl.value(found[0]))
            if len(readings)==len(bank)-1 and len(set(readings))==1:
                yield (role,readings[0],False)


def infer(facts,parts,ref,p,wide,missing=False,trials=()):
    current=None if missing else dl.value(p)
    window=parameter.profile(facts,parts,ref,p)
    signals=defaultdict(set)
    precise=set()
    if current:
        signals[current].add("installed")
    if window["target"]:
        signals[float(window["target"])].add("inverse target")
    fixed=label(p["kind"],p.get("library") or "")
    if fixed and not missing:
        signals[float(fixed)].add("marked family")
        precise.add(float(fixed))
    w=wide.get(ref,{})
    if w.get("valid") and w.get("estimate") and not missing:
        signals[float(w["estimate"])].add("masked")
    if missing:
        # Bind only estimates for this exact slot, with a functional pin witness.
        for trial in trials:
            if trial["ref"]!=ref or not trial["missing"]:
                continue
            for vote in trial["votes"]:
                if {"estimate","first"}<=set(vote["evidence"]) and vote["si"]>0:
                    q=vote["si"]*(1 if p["kind"]=="R" else 1e12)
                    signals[float("%.11g"%q)].add("pin prediction")
    modes=set()
    for mode,q,hard in channels(facts,parts,ref,p):
        if q>0:
            modes.add(mode)
            signals[q].add(mode)
            if hard:
                precise.add(q)
    domain=[]
    for q,evidence in sorted(signals.items()):
        # Jointly require a legal part value and a compatible intent. A broad
        # operating range on its own supplies no nominal.
        fresh=dl.rules(facts,parts,ref,p["kind"],sorted(dl.wires(p)),q)
        allowed=parameter.fits(q,window) and not any(
            row["violation"] or row.get("conditional") for row in fresh)
        component=bool(modes&evidence)
        supported=bool(precise=={q} and ("marked family" not in evidence or "masked" in evidence))
        peer=bool(evidence&{"address bias","data bus bias","channel bias","i2c_pullup",
                            "xtal_load","type_c_rd"})
        if not precise and peer and ("masked" in evidence or "pin prediction" in evidence):
            supported=True
        bounds=w.get("interval")
        if bounds and not bounds[0]<=q<=bounds[1] and not precise:
            allowed=False
        domain.append(dict(q=q,intents=sorted(modes&evidence),evidence=sorted(evidence),
                           feasible=allowed,authorized=bool(supported and allowed),
                           witnessed=component))
    allowed=[x for x in domain if x["authorized"]]
    match=[x for x in domain if x["feasible"] and (x["witnessed"] or "pin prediction" in x["evidence"])]
    choice=allowed[0] if len(allowed)==1 else match[0] if not allowed and len(match)==1 else None
    violation=bool(current and not parameter.fits(current,window))
    contradiction=bool(current and choice and choice["q"]!=current and
                       (violation or (w.get("valid") and w.get("outside") and w.get("extreme")
                        and max(current,choice["q"])>=8*min(current,choice["q"]))))
    return dict(ref=ref,missing=missing,measured=current,modes=sorted(modes),domain=domain,
                window=window,choice=choice["q"] if choice else None,contradiction=contradiction,
                supported=bool(choice and choice["authorized"] and not (precise-{choice["q"]})))


def assignments(data,prior):
    facts,parts,doc=analyze(data)
    bad=dl.disputed(doc)
    result=[]
    for ref,p in sorted(parts.items()):
        if dl.value(p) and not bad&dl.wires(p):
            row=infer(facts,parts,ref,p,prior["wide"])
            if row["modes"] or row["contradiction"] or row["window"]["modes"]:
                result.append(row)
    return result


def empty(facts,parts,slot,prior):
    kind=slot["kind"]
    ref=slot["ref"] or kind+"?"
    p=dict(kind=kind,library="",pkg=slot.get("pkg",""),sch="",pcb="",ambiguous=False,
           pads={str(i):(n,[n]) for i,n in enumerate(slot["nets"])})
    return infer(facts,parts,ref,p,prior["wide"],True,prior["trials"])
