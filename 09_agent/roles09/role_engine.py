"""Role-aware competing hypotheses and conservative recovery using only the damaged pair."""
from fractions import Fraction
from collections import Counter
import math
from role_inputs import read, analyze
import nominal_engine as base
import intent_engine as previous
from intent_engine import readings, choose, hypotheses
from geo_rebuild import quantity, signature, ends, templates, alternatives, ref_for
from lce_specguard.field_constraints import verify_constraints
from field_facts import model_sites
import chain
import branch_gate
import role_spice


def residual_span(doc):
    """Two free routed ends and a matching symbol span can block an incomplete repair."""
    if len(doc["sch"].findall(".//sheets/sheet"))!=1:
        return None
    loose,layers,packages=ends(doc)
    names={x.get("name") for x in doc["sch"].findall(".//parts/part")}
    kinds=set()
    for k,p,inst,e,links in templates(doc,packages):
        nets={tuple(sorted((a[0],b[0]))) for _,_,a,b in alternatives(loose,[x[2] for x in links])
              if a[0]!=b[0] and any(g.find("label") is None for _,g in (a,b))}
        if not nets:
            continue
        for layer,pads in layers.items():
            offsets=[(-x[3][0],x[3][1]) if layer=="16" else x[3] for x in links]
            for _,_,a,b in alternatives(pads,offsets):
                if a[1]==b[1]==1 and tuple(sorted((a[0],b[0]))) in nets:
                    kinds.add(k)
    if len(kinds)==1:
        return "lost:"+ref_for(next(iter(kinds)),names)[0]


def close(v,q):
    return bool(v and q and math.isclose(float(v),float(q),rel_tol=1e-8))


def authority(info,q,support,guess,source,current,allowed,conditions,second):
    """Separate functional support from marking votes; a typical value is not a limit."""
    role=info["role"]
    votes=support.get(q,{})
    complete=all(c["complete"] for c in conditions)
    hard=any(c["constrained"] and c["complete"] for c in conditions)
    match=bool(guess and guess["basis"] in ("device_function","symmetry")
               and "estimate" in votes and "first" in votes)
    symmetric="symmetric" in votes and ("first" in votes or "estimate" in votes)
    supported=bool(("peer" in votes or "local" in votes) and
                   ("estimate" in votes or "first" in votes))
    inferred=role not in ("unknown","cross_rail")
    typical="datasheet" in votes
    ratio=max(current/q,q/current) if current and q else 0
    outside=bool(current and guess and not guess["low"]<=current<=guess["high"])
    anomalous=False
    if current and q and second and (supported or match or symmetric):
        anomalous=bool(outside and ratio>=8 and (match or symmetric or inferred))
    rail=role in ("regulator_input","regulator_output","bulk","decoupling")
    if rail and current and 100000<=current<=100000000:
        anomalous=False
    contradict=bool(hard and current and current not in allowed)
    conflict=role=="cross_rail" or (rail and not current and not match and not typical
                                     and not symmetric and "local" not in votes)
    return dict(complete=complete,feasible=q in allowed,fixed=source=="fixed",
        hardCorrection=bool(contradict and second and (symmetric or (match and typical))),
        outlier=anomalous,conflict=conflict,paired=symmetric,
        function=bool((typical and ("estimate" in votes or "first" in votes))
                      or (match and inferred)),consensus=bool(supported and (match or "local" in votes)))


def nominate(r,p,peers,slot,options,guess,second,facts,cache):
    kind=r[0]
    info=role_spice.identify(facts,peers,r,p)
    ranked,weights,roles,current,bank,fixed=hypotheses(r,p,peers,slot,options,guess,second)
    factor=1 if kind=="R" else 1e-12
    if info.get("preferredSI"):
        preferred=Fraction(str(info["preferredSI"]))/Fraction(str(factor))
        weights[preferred]["datasheet"]=4
        roles.setdefault(preferred,info["mapped"])
    for v in weights:
        if any(z["kind"]==kind and quantity(z["sch"],kind)==v==quantity(z["pcb"],kind)
               for z in peers.values()):
            weights[v]["board"]=0
        if roles.get(v)==info["mapped"] and info["mapped"]!="diagnostic":
            weights[v]["role"]=1
    ranked=sorted(weights,key=lambda v:(-sum(weights[v].values()),v))
    defaults=[100,4700,10000,100000] if kind=="R" else [22,1000,100000,10000000]
    tests=list(dict.fromkeys(float(v)*factor for v in [*ranked[:6],current,*defaults] if v))
    allowed,obs=run_conditions(facts,peers,r,p,[info["role"],*roles.values()],tests,cache) if tests else (set(),[])
    feasible={q for q in ranked if float(q)*factor in allowed}
    q,src=choose(r,ranked,weights,roles,current,bank,fixed,feasible)
    # An empty BOM slot can be synthesized from the embedded symbol and land
    # pattern, with a functional estimate even when there is no in-board peer.
    if not q and not current and not fixed and ranked and ranked[0] in feasible:
        top=ranked[0]
        v=weights[top]
        support=sum(v.values())
        runner=max([sum(weights[z].values()) for z in feasible-{top}]+[0])
        if support-runner>=2 and (("datasheet" in v and ("estimate" in v or "first" in v))
           or ("estimate" in v and "first" in v and "role" in v)):
            q,src=top,"functional synthesis"
    return info,ranked,weights,roles,current,feasible,q,src,tests,obs


def run_conditions(facts,parts,r,p,roles,values,folder):
    records=[]
    seen=[]
    possible=set(values)
    for role in list(dict.fromkeys([*roles,"diagnostic"])):
        if len(seen)>=3:
            break
        if any(t["role"]=="diagnostic" for t in records):
            break
        result=role_spice.evaluate(facts,parts,r,p,role,values,folder)
        if not result["grounded"]:
            continue
        condition=result["condition"]
        if condition in seen:
            continue
        seen.append(condition)
        if not result["complete"]:
            possible.clear()
        elif result["constrained"]:
            possible={q for q in possible if any(math.isclose(q,v,rel_tol=1e-8) for v in result["allowed"])}
        records.append(dict(role=role,**{k:result[k] for k in
            ("condition","complete","constrained","reason","allowed","count","runs","cacheHits","results")}))
        if len(seen) and role=="diagnostic":
            break
    return possible,records


def sweep(facts,parts,touched,folder):
    """Check a repaired network against its new neighbours. Never supply clean values."""
    records=[]
    for ref,p in sorted(parts.items(),key=lambda item:(item[0] not in touched,item[0])):
        q=quantity(p["sch"],ref[0])
        if not q or q!=quantity(p["pcb"],ref[0]):
            continue
        x=float(q)*(1 if ref[0]=="R" else 1e-12)
        values=[x*.5,x,x*2]
        sim=role_spice.evaluate(facts,parts,ref,p,"diagnostic",values,folder)
        if not sim["grounded"]:
            continue
        records.append(dict(ref=ref,edited=ref in touched,violation=sim["constrained"] and
            sim["complete"] and x not in sim["allowed"],
            **{k:sim[k] for k in ("complete","constrained","runs","cacheHits",
                "reason","count","condition","results")}))
    return records


def stage(data,answer,masked,extra,independent,folder,cache,original_ctx):
    ctx=previous.expand(original_ctx)
    facts,parts,doc,clue,slot,strong,sites,changes,targets=ctx
    guesses,others,valid=readings(masked,extra,original_ctx[-1],targets)
    raw=model_sites(independent) if chain.valid(independent) else set()
    pending=set()
    trials=[]
    rebuilt=None
    actions={k:v for k,v in changes.items() if v is not None}
    proofs={k:dict(direct=True,fixed=True,feasible=True,complete=True) for k in actions}
    if not chain.valid(answer) or not answer.get("rules") or not valid or not chain.valid(independent):
        pending.add("incomplete audit")
    # Single-domain corrections are known exactly for the purpose of interpreting
    # other branches. Do not borrow an unresolved target as independent evidence.
    corrected={}
    for r,p in parts.items():
        if r in targets:
            continue
        if changes.get("value:"+r):
            p=dict(p,pcb=changes["value:"+r])
        if any(changes.get("open:"+r+"."+pad) for pad in p["pads"]):
            p=dict(p,pads={pad:(n,[n] if changes.get("open:"+r+"."+pad)==n else nets)
                           for pad,(n,nets) in p["pads"].items()})
        corrected[r]=p
    rolemap={r:role_spice.identify(facts,corrected,r,p)["role"] for r,p in corrected.items()}
    for r,p in targets.items():
        missing=r not in parts
        k=r[0]
        factor=1 if k=="R" else 1e-12
        key=("lost:" if missing else "common:")+r
        if missing:
            sites=[a for a in sites if not a.startswith("lost:"+k)]+[key]
        guess=guesses.get(r)
        options=strong if missing else []
        (info,ranked,weights,roles,current,feasible,q,src,tests,obs)=nominate(
            r,p,corrected,slot if missing else None,options,guess,others.get(r,[]),facts,cache)
        rolemap[r]=info["role"]
        proof=authority(info,q,weights,guess,src,current,feasible,obs,key in raw)
        if current and not missing:
            bad=any(c["complete"] and c["constrained"] for c in obs) and current not in feasible
            outside=guess and not guess["low"]<=current<=guess["high"]
            # A board can be out of spec without the manufacturer prescribing a unique replacement.
            if bad or (outside and (key in raw or q or current*10<guess["low"] or current>10*guess["high"])):
                sites.append(key)
            if key in sites and not bad and not proof["fixed"] and key not in raw and (
                    (info["role"] in ("regulator_input","regulator_output","decoupling","bulk")
                    and 100000<=current<=100000000) or src=="observed supported" and not outside):
                sites=[x for x in sites if x!=key]
        if key in sites:
            if q and missing:
                rebuilt=base.resolve(options,q)
            if q and not missing:
                if key in actions and quantity(actions[key],k)!=q:
                    pending.add(key)
                else:
                    actions[key]=base.marked(q,k)
            if q:
                proofs[key]=proof
        trials.append(dict(ref=r,missing=missing,source=src,role=roles.get(q,"diagnostic"),
            function=info["role"],basis=info["evidence"],values=tests,count=len(tests),
            runs=sum(t["runs"] for t in obs),conditions=obs,feasible=len(feasible),
            chosen=float(q)*factor if q else None,
            votes=[dict(si=float(v)*factor,evidence=sorted(weights[v]),weight=sum(weights[v].values()),
                        role=roles.get(v)) for v in ranked[:6]]))
    sites=set(sites)
    for site in raw:
        if site.startswith("common:") and site[7:] in parts and site not in sites:
            r=site[7:]
            if "value:"+r not in sites:
                sites.add(site)
        if site.startswith("lost:") and not any(x.startswith(site[:6]) for x in sites):
            if site[5:] not in parts:
                pending.add(site)
    if not any(x.startswith("lost:") for x in sites):
        try:
            gap=residual_span(doc)
        except (AttributeError,ValueError,KeyError,IndexError,TypeError,StopIteration):
            gap=None
            pending.add("unresolved geometry")
        if gap:
            sites.add(gap)
    sites.update(actions)
    state,checks,retained,witness=branch_gate.apply_batch(
        data,doc,actions,rebuilt,proofs,folder.parent/"branches")
    pending.update(sites-set(retained))
    status=dict(sites=sorted(sites),checks=checks,pending=sorted(pending),roles=rolemap,
        preview=retained,candidate=False,rebuilt=False,trials=trials,reason="no supported repair")
    if witness:
        status["attest"]=witness
    if pending:
        return dict(status,reason="pending branches")
    if not retained:
        return status
    touched={key.split(":")[1].split(".")[0] for key in retained}
    after,post,_=analyze(state)
    audit=verify_constraints(post,answer["rules"])
    invalid={ref for ref in touched if ref not in audit or not audit[ref]["connected"]
             or not audit[ref]["agrees"] or not audit[ref]["test"]}
    if invalid:
        retained=branch_gate.withdraw(doc,data,actions,rebuilt,checks,invalid,folder.parent/"rechecked")
        return dict(status,reason="branch recheck failed",preview=retained,pending=sorted(sites-set(retained)))
    observed=sweep(after,post,touched,cache)
    status["operating"]=observed
    failures=[t["ref"] for t in observed if not t["complete"] or t["violation"]]
    if failures:
        retained=branch_gate.withdraw(doc,data,actions,rebuilt,checks,set(failures),folder.parent/"rechecked")
        return dict(status,reason="operating veto",preview=retained,pending=sorted(
            (sites-set(retained))|{"operating:"+r for r in failures if r not in touched}))
    outside=[r for r in sorted(touched) if audit[r]["state"]=="outside"]
    branch_gate.snapshot(folder,state)
    return dict(status,candidate=True,rebuilt=bool(rebuilt),preview=[],touched=sorted(touched),
                outside=outside,reason="staged")
