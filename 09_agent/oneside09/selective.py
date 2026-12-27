"""Compose edits on copies. Separate local retention, objections and whole-board eligibility."""
from fractions import Fraction

from single_inputs import analyze,check,read
from cycle import ref,unresolved,changes
from joint_scan import gate,marked,old
from reaudit import verify_delta
import device_limits as dl
import after_check
import device_panel as panel
import cf_audit
import chain
import coupled
import masked_residual as masked
import one_proof
import landing_single


def prove(state,prior,ops):
    trials=list(prior["trials"])+[dict(ref=ref(s),missing=True) for s in ops if s.startswith("lost:")]
    rows=one_proof.infer_all(state,prior["wide"],trials)
    return {r:{k:t[k] for k in ("q","reason","evidence","unique","single","block","conflict")}
            for r,t in rows.items()}


def verified(before,after,ops):
    if not ops or verify_delta(before,after,ops):
        return False
    if any(s.startswith("lost:") for s in ops):
        return landing_single.valid(before,after,ops)
    return coupled.valid(before,after,ops)


def check_items(before,state,ops,proof):
    result=panel.inspect_edits(before,state,ops,proof)
    if any(s.startswith("lost:") for s in ops) and verified(before,state,ops):
        # An extension may accept a different exact inversion for a new footprint.
        written,added=changes(state,ops)
        prefix=gate.assemble(analyze(before)[2],written,None) if written else before
        others=[s for s in ops if not s.startswith("lost:")]
        result=panel.inspect_edits(before,prefix,others,proof) if others else []
        result.append(dict(site="lost:"+added,ok=dl.joined(analyze(state)[1][added]),
                           reason="insertion and prefix inverted separately"))
    for item in result:
        t=proof.get(ref(item["site"]),{})
        if t.get("block") or t.get("conflict"):
            item.update(ok=False,reason="unresolved device evidence")
    return result


def record(folder,state,key):
    check(gate.snapshot(folder/key,state)==state,"candidate changed on disk")


def extend(data,state,ops,prior,folder,proof):
    steps=[]
    attempted=set()
    claims=set()
    landing={}
    for index in range(7):
        todo=sorted(panel.conflicts(proof)-attempted)
        if todo:
            site=todo[0]
            attempted.add(site)
            claims.add(site)
            r=ref(site)
            _,parts,doc=analyze(state)
            p=parts[r]
            if (any(ref(s)==r for s in ops) or not dl.joined(p) or
                    any(not (m:=dl.rated(p[k],r[0])) or m[1] is not None for k in ("sch","pcb"))):
                continue
            val=marked(Fraction(str(proof[r]["q"])),r[0])
            patch=gate.assemble(doc,{site:val},None)
            cause="single ordering proof" if proof[r]["single"] else "independent nominal"
        elif not landing and not any(s.startswith("lost:") for s in ops):
            patch,landing=landing_single.propose(state,prior)
            if landing.get("claim"):
                claims.add(landing["claim"])
            if patch is None:
                break
            r=landing["ref"]
            site="lost:"+r
            cause="paired free terminals"
        else:
            break
        record(folder,patch,"extra-%d"%index)
        fresh=prove(patch,prior,ops+[site])
        residual,hold,_=unresolved(patch)
        ok=bool(verified(state,patch,[site]) and verified(data,patch,ops+[site]) and
                not (residual-unresolved(state)[0]) and site not in residual and
                not (panel.conflicts(fresh)-panel.conflicts(proof)))
        if site.startswith("common:"):
            ok=bool(ok and panel.certified(fresh.get(r),analyze(patch)[1][r]) and
                    fresh[r]["q"]==proof[r]["q"])
        steps.append(dict(site=site,cause=cause,accepted=ok,residual=sorted(residual),pending=bool(hold)))
        if ok:
            ops=ops+[site]
            state,proof=patch,fresh
        else:
            record(folder,state,"restored-%d"%index)
    return state,ops,steps,proof,claims,landing


def select_local(data,state,ops,items,proof,scan,folder):
    """Retain a reversible subset in a separate folder. Never imply the board is released."""
    if not ops:
        return []
    parts=analyze(state)[1]
    graph=masked.footprints(parts)
    locked={r for r,t in proof.items() if t["block"] or t["conflict"] or t["reason"] in masked.IDENTITY}
    locked.update(ref(a["site"]) for a in scan["alerts"] if a["site"] and a["block"])
    locked.update(ref(t["site"]) for t in items if not t["ok"])
    locked.update(ref(s) for s in ops if s.startswith(("common:","lost:")) and
                  not panel.certified(proof.get(ref(s)),parts[ref(s)]))
    selected=[s for s in ops if not s.startswith("lost:") and not graph[ref(s)]&locked]
    if not selected:
        return []
    only=gate.assemble(analyze(data)[2],changes(state,selected)[0],None)
    if not verified(data,only,selected) or unresolved(only)[0]-unresolved(data)[0]:
        return []
    if not all(i["ok"] for i in check_items(data,only,selected,proof)):
        return []
    record(folder,only,"local")
    return selected


def prepare(data,prior,baseline,folder,cache):
    plan=baseline["plan"]
    source=read(folder/"examined") if plan["preview"] else data
    oldops=plan["edits"]
    initial=prove(source,prior,oldops)
    first=masked.evaluate(data,source,oldops,initial,prior["wide"])
    bclaims=set(plan["claims"])|panel.alarms(first)
    state,ops,steps,proof,extra,landing=extend(data,source,list(oldops),prior,folder,initial)
    scan=masked.evaluate(data,state,ops,proof,prior["wide"]) if state!=source else first
    same=bool(plan["preview"] and source==state)
    remaining=panel.scan(data,state,prior["wide"])
    claims=bclaims|extra|panel.alarms(scan)|panel.alarms(remaining)
    reasons=panel.blockers(scan)+panel.blockers(remaining)
    identity=dict(proof)
    for r,previous in baseline["proofs"].items():
        if (previous["reason"] in masked.IDENTITY and r in proof and
                not proof[r]["unique"] and not proof[r]["block"]):
            identity[r]=dict(proof[r],reason=previous["reason"])
    notes=masked.isolate(data,state,ops,identity,scan)
    if any(not n["cleared"] for n in notes):
        reasons.append("identity dispute within component group")
    facts,parts,_=analyze(state)
    inferred={ref(s) for s in ops if s.startswith(("common:","lost:"))}
    exact=all(panel.certified(proof.get(r),parts[r]) for r in inferred)
    if landing.get("ref") and "lost:"+landing["ref"] in ops:
        exact=bool(exact and landing.get("unique") and not landing.get("returnOutline"))
    items=[]
    local=[]
    audit=None
    simulations=[]
    if ops:
        record(folder,state,"selected")
        items=check_items(data,state,ops,proof)
        if not verified(data,state,ops) or not all(t["ok"] for t in items):
            reasons.append("combined edit mismatch")
        local=select_local(data,state,ops,items,identity,scan,folder)
        audit=cf_audit.inspect(data,state)
        if panel.conflicts(proof):
            reasons.append("remaining exact nominal mismatch")
        if not exact:
            reasons.append("unproven inferred value")
        barriers=set(plan["barriers"])-{"conflicting component identities"}
        if state!=source or (inferred and exact):
            barriers-=set(panel.blockers(baseline["finalScan"]))
            barriers-={"unresolved original alert","remaining electrical evidence","unresolved input claim",
                       "residual after joint rewrite","unresolved nominal conflict"}
            if exact:
                barriers-={"conditional nominal","assumptions only","unsupported inferred value"}
            left,hold,_=unresolved(state)
            if left or hold:
                reasons.append("remaining electrical evidence")
            pending=claims-set(ops)
            if landing.get("claim") and "lost:"+str(landing.get("ref")) in ops:
                pending.discard(landing["claim"])
            if pending:
                reasons.append("pending input alarm")
            reasons.extend(after_check.review(data,state,prior["wide"])[0])
            if not reasons and not barriers:
                simulations=old.sweep(facts,parts,{ref(s) for s in ops},cache)
                if any(not t["complete"] or t["violation"] for t in simulations):
                    reasons.append("electrical verification failed")
        reasons.extend(barriers)
        for veto in audit["veto"]:
            ok=bool(inferred and exact and veto in {"unresolved capacitor alternatives",
                "indistinguishable in network","mixed bank with inferred nominal","multiple inferred nominals"})
            notes.append(dict(site="network",cleared=ok,reason=veto))
            if not ok:
                reasons.append(veto)
    offered=bool(ops and (not reasons or (same and plan["proposal"])))
    newplan=dict(plan,preview=bool(ops),proposal=offered,edits=ops,
                 claims=sorted(claims),steps=plan["steps"]+steps,barriers=sorted(set(reasons)))
    return dict(plan=newplan,claims=sorted(bclaims),guards=panel.blockers(first),scan=first,
                finalScan=scan,proofs=proof,individual=items,audit=audit,exact=exact,
                sameCandidate=same,arbitration=notes,local=local,landing=landing,
                simulations=len(simulations))


def decide(data,folder,branch,a,review):
    plan=branch["plan"]
    notes=list(branch["arbitration"])
    reasons=list(plan["barriers"])
    if plan["proposal"] and not reasons:
        state=read(folder/"selected")
        check(cf_audit.inspect(data,state)==branch["audit"],"independent reinspection drift")
        check(check_items(data,state,plan["edits"],branch["proofs"])==branch["individual"],
              "edit reinspection drift")
        raw,screen=chain.inspection(state)
        answer=review["answer"]
        valid=chain.valid(answer)
        if not valid or answer.get("uncertain",True) or screen["unsafe"] or screen["uncertainSlot"]:
            reasons.append("unresolved independent review")
        for s in chain.verdict(screen,answer)["sites"]:
            t=branch["proofs"].get(ref(s),{})
            cleared=bool(s.startswith("common:") and t.get("unique") and not t["conflict"]
                         and not t.get("block") and t.get("q")==dl.value(analyze(state)[1][ref(s)]))
            notes.append(dict(site=s,cleared=cleared,reason="checked exact nominal" if cleared
                              else "unresolved independent evidence"))
            if not cleared:
                reasons.append("unresolved independent evidence")
    return dict(A=a,B=bool(a and not branch["guards"]),C=bool(plan["proposal"] and not reasons),
                barriers=sorted(set(reasons)),arbitration=notes)
