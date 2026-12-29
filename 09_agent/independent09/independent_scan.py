"""Reinspect a single board without the edit list, previous warnings or an original."""
from collections import defaultdict
from math import isfinite, log10, floor
import re

from trial_inputs import analyze
from counter import inspect_all
import device_limits as dl
import masked_residual as mask
import order_release
from reaudit import inspect_input
import remnant
import view_order


def estimates(wide):
    # Persist only the numerical masked response. Recompute suspicion and roles on re-open.
    return {r: dict(preferred=w["estimate"], low=w["interval"][0], high=w["interval"][1],
                    basis="unspecified")
            for r,w in wide.items() if w.get("valid") and w.get("estimate") is not None
            and len(w.get("interval", ())) == 2}


def irregular_cap(q):
    # Weak purchasing prior only. Never supplies a replacement nominal.
    if not q or q <= 0 or not isfinite(q):
        return False
    scaled = q / 10**floor(log10(q))
    standard = (1,1.1,1.2,1.3,1.5,1.6,1.8,2,2.2,2.4,2.7,3,3.3,3.6,3.9,4.3,
                4.7,5.1,5.6,6.2,6.8,7.5,8.2,9.1)
    return min(abs(scaled-v)/v for v in standard) > .01


def numbers(doc):
    names = {p.get("name","") for root,tag in (("sch","part"),("brd","element"))
             for p in doc[root].iter(tag)}
    drawing = remnant._terminals(doc)
    nets = {v[0] for v in drawing.values() if v[2] in ("wire","junction","direct")}
    _, layers = remnant._routes(doc)
    corroboration = {v[0] for t in layers.values() for v in t.values()
                     if v[1] == 1 and v[0] in nets}
    result = {}
    for kind in "RC":
        r,basis = remnant._reference(kind, names)
        if basis not in ("interior","neighbours") or r in names:
            continue
        result["lost:"+r] = bool(corroboration and len(nets) >= 2)
    return result


def neighbors(facts, parts):
    """Leave each part out. Compare rail and terminal roles across independent nets."""
    ports = defaultdict(list)
    for ds,_,pins in facts["devices"]:
        for pin,net in pins:
            ports[net].append((ds,re.sub(r"[0-9]+$","#",pin.upper())))
    for p in parts.values():
        for net in dl.wires(p):
            ports[net].append((p["kind"],p["pkg"]))
    def key(net):
        return ("rail",net) if mask.rail(net) else ("signal",tuple(sorted(ports[net])))
    groups = defaultdict(list)
    for r,p in parts.items():
        nets = dl.wires(p)
        if len(nets)!=2 or not dl.joined(p) or all(mask.rail(n) for n in nets):
            continue
        groups[p["kind"],p["pkg"],tuple(sorted(key(n) for n in nets))].append(r)
    targets = {}
    for group in groups.values():
        if len(group) < 4:
            continue
        for r in group:
            checks = [s for s in group if s!=r]
            values = {dl.value(parts[s]) for s in checks}
            nets = {frozenset(dl.wires(parts[s])) for s in checks}
            if (len(values)==1 and all(values) and len(nets)>=3 and
                    frozenset(dl.wires(parts[r])) not in nets):
                targets[r] = next(iter(values))
    return targets


def census(pair, predictions):
    """Independent verification channel. Display filters have no input to this routine."""
    facts,parts,doc = analyze(pair)
    wide = inspect_all(facts,parts,predictions)
    hard = set(inspect_input(pair,wide)["sites"])
    reasons = defaultdict(set)
    for site in hard:
        reasons[site].add("structural or electrical")
    for site,backed in numbers(doc).items():
        if backed:
            reasons[site].add("number gap with free trace and drawing")
            hard.add(site)
        else:
            reasons[site].add("unresolved numbering gap")
    rated = view_order.inspect(pair)
    options = order_release.selection(pair)
    peers = neighbors(facts,parts)
    targets = {}
    assessed = 0
    for r,p in sorted(parts.items()):
        site = "common:"+r
        if p["ambiguous"]:
            reasons["identity:"+r].add("ambiguous attachment")
            continue
        for pin,(expected,actual) in p["pads"].items():
            if actual != [expected]:
                contact = "open:"+r+"."+pin if not actual else "wrongnet:"+r+"."+pin
                reasons[contact].add("physical attachment")
                hard.add(contact)
        q = dl.value(p)
        if q is None or not dl.joined(p):
            continue
        assessed += 1
        w = wide[r]
        estimate = w.get("estimate")
        code = rated.get(r,{})
        if code.get("discrepancy") or (r in options and options[r]!=q):
            hard.add(site)
            reasons[site].add("order or option conflicts with nominal")
        if code.get("q")==q or (options.get(r)==q and w["fixedMatch"]):
            continue
        if r in peers and peers[r]!=q:
            reasons[site].add("different from matched channels")
            if w["outside"] and w["extreme"] and estimate==peers[r] and not w["fixedMatch"]:
                hard.add(site)
                targets[r]=float(peers[r])
        if w["extreme"] and (w["corroborated"] or w["fixedConflict"] or w["asymmetric"]):
            hard.add(site)
            reasons[site].add("independent masked discrepancy")
        elif mask.severe(q,w):
            reasons[site].add("far outside masked range")
        if (p["kind"]=="C" and w["role"] in ("decoupling","reservoir")
                and irregular_cap(q) and estimate and max(q/estimate,estimate/q)>=4):
            reasons[site].add("unusual bypass nominal")
    return dict(passives=len(parts),assessed=assessed,definite=sorted(hard),
                alerts=sorted(reasons),doubts=sorted(set(reasons)-hard),targets=targets,
                reasons={k:sorted(v) for k,v in sorted(reasons.items())})


def display(previous, inventory):
    # Never use the resulting list as a release condition.
    alarms = set(previous["plan"]["claims"]) | set(inventory["definite"])
    advice = (set(previous["suggestions"]) | set(inventory["doubts"])) - alarms
    return sorted(alarms),sorted(advice)


def decision(inspection, authorization):
    if not authorization or inspection["alerts"]:
        return False
    return bool(inspection["passives"])
