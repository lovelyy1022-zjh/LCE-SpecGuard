"""Inverse electrical constraints. R in ohms, C in pF. No access to cases or repair decisions."""
from fractions import Fraction
from math import isfinite, log, pi
import re

import limit_inputs  # set up the frozen analysis modules
import role_spice
from rated_guard import rated, nets


def inverse(c):
    """Return (low, high, engineering target, mode). None is an open end, not an invented bound."""
    mode=c["mode"]
    def bound(low=0.,high=None,target=None):
        for z in (low,high,target):
            if z is not None and not isfinite(z):
                raise ValueError("nonfinite circuit parameter")
        return (max(0.,low),high,target,mode)
    if mode=="usb_rd":
        return bound(4080,6120,5100)
    if mode=="usb_series":
        q=c["nominalOhm"]
        return bound(q,q,q)
    if mode in ("regulator_input","regulator_output","hold_resistor","hold_current"):
        req=c.get("minTotalF")
        if c.get("requiredHoldS"):
            dt=c["requiredHoldS"]
            if mode=="hold_current":
                req=max(req or 0,dt*c["currentA"]/(.05*c["railV"]))
            elif mode=="hold_resistor":
                req=max(req or 0,dt/(-log(.95)*c["resistanceOhm"]))
        if req:
            return bound((req-c.get("parallelF",0))*1e12)
    if mode in ("i2c","translated_sda"):
        # Bound conductance after accounting for other pull-ups and the residual sink budget.
        v=c["railV"]-.4
        if v<=0:
            return None
        current=.003
        if mode=="translated_sda":
            current-=(c["peerV"]-.4)/c["peerOhm"]
        parallel=sum(1/r for r in c.get("sameOhm",[]))
        budget=current/v-parallel
        if c.get("pin","SDA")=="SDA":
            if budget<=0:
                return bound(1.,0.)
            low=1/budget
        else:
            low=0.
        cap=c.get("shuntF",0)+c.get("pinTestF",0)
        minimum=log(7/3)*cap/c["maxRiseS"]-parallel if cap else 0
        if minimum>0 or low:
            return bound(low,1/minimum if minimum>0 else None)
    if mode=="divider" and "tapRangeV" in c:
        low,high=c["tapRangeV"]
        v,r=c["railV"],c["peerOhm"]
        if not 0<low<=high<v:
            return bound(1.,0.)
        if c["upperTarget"]:
            return bound(r*(v/high-1),r*(v/low-1))
        return bound(r*low/(v-low),r*high/(v-high))
    if mode in ("lowpass","highpass","rc_resistor") and "bandHz" in c:
        lo,hi=c["bandHz"]
        if not 0<lo<=hi:
            raise ValueError("invalid band")
        scale=1/c["shuntF"] if mode=="rc_resistor" else 1e12/c["resistanceOhm"]
        offset=0 if mode=="rc_resistor" else c.get("parallelF",0)*1e12
        return bound(scale/(2*pi*hi)-offset,scale/(2*pi*lo)-offset)
    return None


def intersection(rows):
    lower=max([0.]+[r[0] for r in rows])
    upper=min([r[1] for r in rows if r[1] is not None],default=None)
    exact={q for _,_,q,_ in rows if q is not None}
    possible=upper is None or upper>=lower*(1-1e-10)
    preferred=next(iter(exact)) if len(exact)==1 else None
    result=dict(min=lower,max=upper,satisfiable=possible,target=preferred,modes=sorted({r[3] for r in rows}))
    if preferred and not fits(preferred,result):
        result["target"]=None
    return result


def fits(q,s):
    return bool(q is not None and s["satisfiable"] and float(q)>=s["min"]*(1-1e-9)
                and (s["max"] is None or float(q)<=s["max"]*(1+1e-9)))


def profile(facts,peers,ref,p):
    """All target markings removed. Skip unmodelled branches and unavailable operating goals."""
    target=dict(p,sch="",pcb="",library="")
    nearby={r:part for r,part in peers.items() if r!=ref}
    result=[]
    try:
        info,extra=role_spice._resolve(facts,nearby,ref,target)
        legacy=role_spice.old._condition(facts,nearby,ref,target,"diagnostic")
        for c in (extra,legacy):
            if c and (entry:=inverse(c)) and entry not in result:
                result.append(entry)
    except (ArithmeticError,LookupError,ValueError,TypeError,AttributeError):
        return intersection([])
    return intersection(result)


def all_profiles(facts,parts,wide):
    result={}
    for ref,p in parts.items():
        window=profile(facts,parts,ref,p)
        mark=rated(p["sch"],ref[0])
        installed=mark[0] if mark else None
        ok=(not p["ambiguous"] and mark and mark==rated(p["pcb"],ref[0]))
        window["violation"]=bool(ok and window["modes"] and not fits(installed,window))
        g=wide.get(ref)
        window["agreesWithMask"]=bool(g and window["modes"] and fits(g.get("preferred",g.get("estimate")),window))
        result[ref]=window
    return result


def solve(facts,parts,r,p,votes,feasible,guess,tests):
    """Intersect SPICE survivors and bounds. A typical interval does not license a replacement."""
    ph=profile(facts,parts,r,p)
    allowed={v for v in feasible if fits(v,ph)}
    preferred=ph["target"]
    exact=Fraction(str(preferred)) if preferred is not None else None
    valid=all(x["complete"] for x in tests)
    constrained=any(x["complete"] and x["constrained"] for x in tests)
    # Explicit topology plus a distinguishing constraint and an independent nominal hypothesis.
    evidence=set(votes.get(exact,{}))
    target=exact if (exact in allowed and valid and constrained and
                     evidence & {"estimate","first","symmetric","fixed"}) else None
    if target is None and len(allowed)==1 and ph["modes"] and constrained and valid:
        only,=allowed
        tags=set(votes.get(only,{}))
        if tags & {"fixed","symmetric","datasheet"} and tags & {"estimate","first"}:
            target=only
    ph["survivors"]=len(allowed)
    ph["supported"]=float(target) if target else None
    return ph,allowed,target


def anchors(facts,p):
    """Check whether both endpoints have a functional connection; unrelated pins do not count."""
    network=nets(p)
    if len(network)!=2:
        return set()
    found=set()
    for name,_,pins in facts["devices"]:
        for k,n in pins:
            if n not in network:
                continue
            other=next(iter(network-{n}))
            if not (role_spice.old._ground(other) or role_spice.old._voltage(other) or
                    re.fullmatch(r"(?:VDD|VCC|VIO|VIN|VBUS|VDDIO)",other.upper())):
                continue
            if p["kind"]=="R":
                if re.search(r"(^|/)(?:N?RESET|N?RST|EN|ENABLE|BOOT[0-9]?|SHDN|STBY|WAKE|INT[0-9]?|DRDY|CS)(?:$|[/#_])",k.upper()):
                    found.add("signal bias")
                elif re.match(r"^(?:CC[12]|SDA|SCL)(?:$|/)",k.upper()):
                    found.add("interface")
            elif re.match(r"^(?:XTAL[12]|XIN|XOUT|OSC[12]|VCAP|VSTORE|CSTORE|BYP|NR)$",k.upper()):
                found.add("dedicated passive pin")
    return found


def supported_slot(facts,p,window,wide,guess,alternatives,allowed,options):
    """Only one family of geometries, matching endpoint function and two masked estimates."""
    if not (wide and guess and len(options)==1 and window["satisfiable"]):
        return None
    target=Fraction(str(guess["preferred"]))
    if target not in allowed or not target or not guess["low"]<=target<=guess["high"]:
        return None
    peers=[q for q,role,basis,order in alternatives if order=="first" and basis=="pin"]
    if peers!=[target] or guess["basis"]!="device_function" or wide["basis"]=="insufficient":
        return None
    if not (wide["low"]<=target<=wide["high"] and Fraction(str(wide["preferred"]))==target):
        return None
    if len(anchors(facts,p))!=1:
        return None
    return target
