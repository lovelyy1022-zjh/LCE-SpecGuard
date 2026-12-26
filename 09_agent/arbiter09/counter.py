"""Masked local analysis, cross-branch iteration and composition on isolated copies."""
from fractions import Fraction
import re

from arb_inputs import analyze
from joint_scan import (old, gate, conditioned, geometry, aligned, bind, simulate, transact,
                        search, marked, resolve, verify_constraints, quantity, crosscheck)
from geo_rebuild import nominal
import unseen


def label(kind, name):
    """Read a component rating, never a bare footprint dimension or voltage."""
    standard = nominal(kind, name)
    if standard:
        return quantity(standard,kind)
    match = re.match(r"^(\d+(?:\.\d+)?|\.\d+)([KkMmRr]([0-9]*)|[pPnNuUµμ]?[fF])(?=$|[-_ (])",name)
    if not match:
        return None
    prefix,unit,tail=match.groups()
    if kind=="R" and not unit.lower().endswith("f"):
        power={"K":1000,"k":1000,"M":1000000,"R":1,"r":1}.get(unit[0])
        if power and not (tail and "." in prefix):
            return Fraction(prefix+("."+tail if tail else ""))*power
    if kind=="C" and unit.lower().endswith("f"):
        scale={"f":10**12,"p":1,"n":1000,"u":10**6,"µ":10**6,"μ":10**6}.get(unit[0].lower())
        if scale:
            return Fraction(prefix)*scale
    return None


def projection(facts,parts,ref):
    """One target at a time, with the marking, library and marking attributes blinded."""
    p=parts[ref]
    own={k:v for k,v in p.items() if k not in ("sch","pcb","library")}
    own.update(sch="",pcb="",library="")
    peers={r:v for r,v in parts.items() if r!=ref}
    info=old.role_spice.identify({"devices":facts["devices"]},peers,ref,own)
    twin,near,bank=old.base.peers(ref,own,peers)
    mirror=next(iter(twin)) if len(twin)==1 else None
    mode=next(iter(near)) if len(near)>=2 and len(set(near))==1 else None
    return info,mirror,mode,bank


def inspect_all(facts,parts,wide):
    out={}
    for r,p in sorted(parts.items()):
        info,twin,mode,bank=projection(facts,parts,r)
        g=wide.get(r)
        q=quantity(p["sch"],r[0])
        value=Fraction(str(g["preferred"])) if g else None
        fixed=label(r[0],p["library"])
        outside=bool(q and g and not g["low"]<=q<=g["high"])
        ratio=crosscheck.distance(q,value)
        paired=bool(q and twin and q!=twin)
        corroborated=bool(value and value in (mode,twin,fixed))
        extreme=bool(outside and ratio>=10 and (q*2<g["low"] or q>2*g["high"]))
        out[r]=dict(role=info["role"], valid=bool(g), estimate=float(value) if value else None,
            fixedMatch=bool(q and fixed==q), fixedConflict=bool(q and fixed and fixed!=q),
            mirror=bool(twin and q and twin==q), asymmetric=paired, typical=bool(mode and mode==q),
            outside=outside, extreme=extreme, corroborated=corroborated,
            suspect=bool((q and fixed and fixed!=q) or (extreme and (not bank or paired)
                and (corroborated or g["basis"] in ("device_function","symmetry")))),
            interval=[g["low"],g["high"]] if g else [])
    return out


def cross_verify(r,p,peers,trial,proof,q,votes,allowed,guess,flags,primary,probe,declared):
    d=crosscheck.shared(r,p,peers,guess,votes,q,allowed,trial["conditions"],
                      trial["function"],primary,probe,declared)
    current=quantity(p["sch"],r[0])
    if not current:
        return d,q
    target=label(r[0],p["library"])
    agreed=bool(q and flags["estimate"] and old.close(q,flags["estimate"]))
    large=flags["extreme"]
    dispute=flags["outside"] and (primary or probe or declared or flags["asymmetric"])
    fixed=bool(target and current!=target and crosscheck.distance(target,current)>=3)
    if not flags["fixedMatch"] and (fixed or dispute or
            (large and flags["corroborated"]) or (primary and probe and declared)):
        d["alarm"]=True
        d["evidence"].append("independent value interval" if dispute else
                            "rating conflict" if fixed else "joint outlier")
    if fixed and target in allowed and (large or primary or probe or declared) and proof["complete"]:
        q=target
        proof.update(feasible=True,fixed=True)
        d.update(alarm=True,replace=True,hold=False)
        d["evidence"].append("marked part and independent conflict")
    if not d["replace"] and d["alarm"] and agreed and q in allowed and proof["complete"]:
        tags=set(votes.get(q,{}))
        anchored=bool(tags & {"fixed","symmetric","datasheet"} or
                      ("peer" in tags and flags["corroborated"] and "first" in tags))
        if anchored and large and (primary or probe) and not flags["fixedMatch"]:
            d.update(replace=True,hold=False)
            d["evidence"].append("masked and local agreement")
    if d["alarm"] and not d["replace"]:
        d["hold"]=True
    return d,q


def resolve_common(facts,parts,actions,skip,guesses,others,wide,first,probe,constraints,cache):
    """Rebuild neighbours after simultaneous corrections. Never feed a predicted value back to itself."""
    initial=dict(actions)
    adjusted=dict(initial)
    seen=set()
    rounds=[]
    trials=[]
    for step in range(4):
        state=tuple(sorted(adjusted.items()))
        if state in seen:
            return None,{}, {},{},trials,rounds
        seen.add(state)
        fixed=conditioned(parts,adjusted,set())
        flags=inspect_all(facts,conditioned(parts,initial,set()),wide)
        choices=dict(initial)
        decisions={}
        proofs={}
        for r in sorted(skip):
            key="common:"+r
            p=parts[r]
            if p["ambiguous"] or not constraints[r]["agrees"]:
                decisions[r]=dict(alarm=False,hold=True,replace=False,evidence=["ambiguous"])
                continue
            peers={name:row for name,row in fixed.items() if name!=r and
                   (name not in skip or "common:"+name in adjusted)}
            guess=guesses.get(r) or wide.get(r)
            trial,proof,q,votes,allowed=simulate(r,p,peers,[],None,guess,others.get(r,[]),
                                                 facts,cache,key in probe)
            trial["iteration"]=step+1
            trials.append(trial)
            decision,q=cross_verify(r,p,peers,trial,proof,q,votes,allowed,guess,flags[r],
                              key in first,key in probe,constraints[r]["state"]=="outside")
            decisions[r]=decision
            if decision["replace"] and q:
                proof.update(outlier=True,conflict=False)
                proofs[key]=proof
                choices[key]=marked(q,r[0])
        rounds.append(dict(round=step+1,selected=sorted(choices),stable=choices==adjusted))
        if adjusted==choices:
            return choices,decisions,proofs,flags,trials,rounds
        adjusted=choices
    return None,{}, {},{},trials,rounds


def stage(data, answer, masked, extra, independent, folder, cache, original_ctx, wide):
    ctx = old.previous.expand(original_ctx)
    facts, parts, doc, clue, prior_slot, prior_opts, proposed, changes, targets = ctx
    guesses, others, valid = old.readings(masked, extra, original_ctx[-1], targets)
    guards = dict(before=unseen.scan(data), after=None)
    hidden=unseen.slots(doc)
    opts, orphan = geometry(prior_opts, hidden, parts)
    if orphan:
        # For an unrepresented package, do not let the original device
        # name, peer suggestions or library nominal rank the hypotheses.
        opts, orphan = geometry([], hidden, parts)
    elif opts:
        for x in opts:
            if x["fixed"] is None:
                x["fixed"]=nominal(x["kind"],x["model"][1])
    if opts and not any(v["slot"] for v in guards["before"]):
        matched = []
    else:
        matched = [v for v in opts if any(x["slot"] and tuple(x["slot"]["brd"]) == v["t"]
                   and tuple(x["slot"]["sch"]) == v["center"] and sorted(v["nets"]) == x["nets"]
                   for x in guards["before"])]
    answer, independent = bind(answer, matched), bind(independent, matched)
    valid = bool(valid and old.chain.valid(answer) and answer.get("rules") and old.chain.valid(independent))
    first = old.model_sites(answer) if old.chain.valid(answer) else set()
    probe = old.model_sites(independent) if old.chain.valid(independent) else set()
    pending = set() if valid else {"incomplete audit"}
    direct = {k:v for k,v in changes.items() if not k.startswith("common:")}
    sites = set(direct)
    actions = {k:v for k,v in direct.items() if v is not None}
    proofs = {k:dict(direct=True) for k in actions}
    alerts = {x[7:] for x in set(proposed)|first|probe|set(changes) if x.startswith("common:")}
    stable_input=conditioned(parts,actions,set())
    flags=inspect_all(facts,stable_input,wide)
    suspects=(set(targets)|alerts|{r for r,x in flags.items() if x["suspect"]}) & parts.keys()
    skip={r for r in suspects if "value:"+r not in direct}
    constraints=verify_constraints(parts,(answer or {}).get("rules",[]))
    revised,cross,checked,_,trials,rounds=resolve_common(facts,parts,actions,skip,guesses,others,
                                                        wide,first,probe,constraints,cache)
    if revised is None:
        pending.add("unstable joint estimate")
    else:
        actions=revised
        proofs.update(checked)
    roles={r:f["role"] for r,f in flags.items()}
    for r,decision in cross.items():
        if decision["alarm"]:
            sites.add("common:"+r)
        if decision["hold"]:
            pending.add("common:"+r)
    # Resolve a missing part in the simultaneously corrected network. No
    # rejected, uncertain or open branch may be borrowed as a reference.
    peers = conditioned(parts, actions, {r for r in skip if cross.get(r,{}).get("hold",True)})
    additions = []
    lost = {k for k in proposed if k.startswith("lost:")}
    scanned = {"lost:"+x["ref"] for x in guards["before"] if x["alarm"] and x["ref"]}
    sites.update(scanned)
    if opts:
        x = opts[0]
        r, k = x["ref"], x["kind"]
        key = "lost:"+r
        sites.add(key)
        source = next((a for a,p in targets.items() if a not in parts and aligned(p,x)), None)
        part = dict(pkg=x["pkg"], kind=k, library="", sch="", pcb="", ambiguous=False,
                    pads={str(i):(n,[n]) for i,n in enumerate(x["nets"])})
        source = source or r
        slot = prior_slot if not orphan and prior_slot and aligned(part,prior_slot) else None
        guess=guesses.get(source) or wide.get(source)
        trial, proof, q, votes, feasible = simulate(
            r, part, peers, opts, slot, guess, others.get(source,[]),
            facts, cache, False)
        chosen,why=unseen.rating(r,part,facts,guess,others.get(source,[]),opts)
        trial["pinEvidence"]=why
        if chosen and chosen in feasible and proof["complete"]:
            q=chosen
            proof.update(feasible=True,function=True,conflict=False)
            trial.update(source="paired pin reconstruction",chosen=float(q)*(1 if k=="R" else 1e-12))
        elif orphan and not (q and proof["function"] and guess and source in wide and
                               old.close(q,wide[source]["preferred"]) and trial["function"]!="unknown"):
            q=None
            trial.update(source="unsupported unseen value",chosen=None)
        trials.append(trial)
        roles[r] = trial["function"]
        proofs[key] = proof
        # Keep different device definitions separate through the XML and
        # connectivity checks. A tie among valid models is not resolved by order.
        for model in sorted({v["model"] for v in opts}):
            chosen = resolve([v for v in opts if v["model"] == model],q)
            if chosen:
                additions.append(chosen)
        if not additions:
            pending.add(key)
    else:
        if not scanned:
            sites.update(lost)
        if any(v["block"] for v in guards["before"]):
            pending.add("unresolved vacancy")
        if any(k.startswith("lost:") and k[5:] not in parts for k in probe):
            pending.add("review vacancy")
    solution, paths = (search(doc,data,actions,additions,proofs,answer)
                       if valid and (actions or additions) else (None,[]))
    added = solution[0] if solution else None
    if paths and not solution:
        pending.add("joint conflict")
    if additions and not added:
        pending.add("unresolved addition")
    state, checks, retained, witness = transact(
        data, doc, actions, added, proofs, folder.parent/"joint-branches")
    pending.update(sites-set(retained))
    if retained:
        guards["after"] = unseen.scan(state)
        if any(x["block"] for x in guards["after"]):
            pending.add("residual vacancy")
    status = dict(sites=sorted(sites), checks=checks, pending=sorted(pending), roles=roles,
                  preview=retained, candidate=False, rebuilt=False, trials=trials, wide=flags, iterations=rounds,
                  reason="no supported repair", inspections=guards, cross=cross,
                  joint=dict(paths=paths, orphan=orphan, models=len(additions), solved=bool(solution)))
    if witness:
        status["attest"] = witness
    if pending:
        return dict(status,reason="pending branches")
    if not retained:
        return status
    if not solution or state != solution[1]:
        raise ValueError("joint transaction mismatch")
    touched={key.split(":")[1].split(".")[0] for key in retained}
    after, post, _ = analyze(state)
    audit = verify_constraints(post, answer["rules"])
    observed = old.sweep(after,post,touched,cache)
    status["operating"] = observed
    failures = {t["ref"] for t in observed if not t["complete"] or t["violation"]}
    if failures:
        if added:
            failures.add(added["ref"])
        kept=gate.withdraw(doc,data,actions,added,checks,failures,folder.parent/"joint-rechecked")
        return dict(status,reason="operating veto",preview=kept,
                    pending=sorted((sites-set(kept))|{"operating:"+r for r in failures}))
    outside = [r for r in sorted(touched) if audit[r]["state"]=="outside"]
    saved=gate.snapshot(folder,state)
    if unseen.scan(saved) != guards["after"]:
        raise ValueError("saved inspection mismatch")
    return dict(status,candidate=True,rebuilt=bool(added),preview=[],touched=sorted(touched),
                outside=outside,reason="staged")
