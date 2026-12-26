"""Constraint-filtered iterative proposals. Transaction and geometric checks inherited from rescan09."""
from limit_inputs import analyze
from joint_scan import (old, gate, conditioned, geometry, aligned, bind, simulate, transact,
                        search, marked, resolve, verify_constraints, quantity)
from counter import cross_verify, inspect_all
from geo_rebuild import nominal
from reaudit import inspect_input
import vacancy
import parameter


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
            limits,allowed,target=parameter.solve(facts,peers,r,p,votes,allowed,guess,trial["conditions"])
            trial["limits"]=limits
            trial["iteration"]=step+1
            trials.append(trial)
            decision,q=cross_verify(r,p,peers,trial,proof,q,votes,allowed,guess,flags[r],
                              key in first,key in probe,constraints[r]["state"]=="outside")
            current=quantity(p["sch"],r[0])
            illegal=bool(current and limits["modes"] and not parameter.fits(current,limits))
            if illegal and proof["complete"]:
                decision["alarm"]=True
                decision["evidence"].append("inverse electrical bound")
                if target and (key in first or key in probe or flags[r]["outside"]):
                    q=target
                    proof.update(feasible=True,hardCorrection=True)
                    decision.update(replace=True,hold=False)
                    trial.update(source="electrical inverse",chosen=float(q)*(1 if r[0]=="R" else 1e-12))
            if (decision["replace"] and q not in allowed) or (illegal and not decision["replace"]):
                decision.update(replace=False,hold=True)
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
    guards = dict(before=vacancy.scan(data), after=None)
    hidden=vacancy.slots(doc)
    opts, orphan = geometry(prior_opts, hidden, parts)
    def shape(x):
        return (x["kind"],x["pkg"],x["model"],x["t"],x["center"],tuple(sorted(x["nets"])))
    # Prefer the independently reconstructed landing and orientation for a matching shape.
    indexed={shape(x):x for x in hidden}
    opts=[dict(indexed[shape(x)],fixed=x.get("fixed")) if shape(x) in indexed else x for x in opts]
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
    profiles=parameter.all_profiles(facts,stable_input,wide)
    review=inspect_input(data,flags)
    for key in review["sites"]:
        if key.startswith("common:"):
            alerts.add(key[7:])
    alerts.update(k for k,v in profiles.items() if v["violation"])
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
    sites.update(review["sites"])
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
        chosen,why=vacancy.rating(r,part,facts,guess,others.get(source,[]),opts)
        limits,feasible,target=parameter.solve(facts,peers,r,part,votes,feasible,guess,trial["conditions"])
        trial["limits"]=limits
        trial["pinEvidence"]=why
        if q not in feasible:
            q=None
            proof["feasible"]=False
        if not chosen and not why.startswith("veto:"):
            chosen=target or parameter.supported_slot(facts,part,limits,wide.get(source),guess,
                                                       others.get(source,[]),feasible,opts)
            if chosen:
                trial["pinEvidence"]="constrained terminal reconstruction"
        if why.startswith("veto:"):
            q=None
            proof.update(feasible=False,conflict=True)
            trial.update(source="vacancy evidence veto",chosen=None)
        elif chosen and chosen in feasible and proof["complete"]:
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
        guards["after"] = vacancy.scan(state)
        if any(x["block"] for x in guards["after"]):
            pending.add("residual vacancy")
    status = dict(parameters=profiles,inputReview=review,sites=sorted(sites), checks=checks, pending=sorted(pending), roles=roles,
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
    if vacancy.scan(saved) != guards["after"]:
        raise ValueError("saved inspection mismatch")
    return dict(status,candidate=True,rebuilt=bool(added),preview=[],touched=sorted(touched),
                outside=outside,reason="staged")
