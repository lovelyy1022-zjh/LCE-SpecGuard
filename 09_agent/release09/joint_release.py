"""Joint, reversible copy transactions. Retained local edits require a separate global gate."""
from fractions import Fraction

import release_inputs
from single_inputs import analyze,check,read
from cycle import ref,unresolved,changes
from joint_scan import gate,marked,old
from reaudit import verify_delta
from order_release import establish, assess
from selective import record, select_local
import device_limits as dl
import after_check
import device_panel as panel
import cf_audit
import coupled
import masked_residual as masked
import gap_release


def verified(before,after,ops):
    if not ops or verify_delta(before,after,ops):
        return False
    if any(s.startswith("lost:") for s in ops):
        return gap_release.valid(before,after,ops)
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


def extend(data,state,ops,prior,folder,proof,cards):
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
            cause="verified order" if r in cards else "independent nominal"
        elif not landing and not any(s.startswith("lost:") for s in ops):
            patch,landing=gap_release.propose(state,prior)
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
        fresh,info=establish(patch,prior,ops+[site])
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
            state,proof,cards=patch,fresh,info
        else:
            record(folder,state,"restored-%d"%index)
    return state,ops,steps,proof,claims,landing,cards


def build(data,prior,baseline,folder,cache):
    base=baseline["plan"]
    source=read(folder.parent/"examined") if base["preview"] else data
    prefix=list(base["edits"])
    initial,cards=establish(source,prior,prefix)
    first,weak,identity=assess(data,source,prefix,initial,cards,prior["wide"],base["claims"])
    claims=set(base["claims"])|identity|panel.alarms(first)
    state,ops,steps,proof,extra,landing,final_cards=extend(
        data,source,prefix,prior,folder,initial,cards)
    claims.update(extra)
    scan,advice,mismatch=assess(data,state,ops,proof,final_cards,prior["wide"],claims)
    remaining=panel.scan(data,state,prior["wide"])
    claims.update(mismatch|panel.alarms(scan)|panel.alarms(remaining))
    reasons=panel.blockers(scan)+panel.blockers(remaining)
    if mismatch:
        reasons.append("remaining ordering or selection mismatch")
    # Identity disputes may only be cleared by unrelated branches or a fresh proof.
    evidence=dict(proof)
    for r,prior_row in baseline["proofs"].items():
        if (prior_row["reason"] in masked.IDENTITY and r in proof and
                not proof[r]["unique"] and not proof[r]["block"]):
            evidence[r]=dict(proof[r],reason=prior_row["reason"])
    notes=masked.isolate(data,state,ops,evidence,scan)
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
    rebuilt=False
    if ops:
        items=check_items(data,state,ops,proof)
        if not verified(data,state,ops) or not all(t["ok"] for t in items):
            reasons.append("combined edit mismatch")
        local=select_local(data,state,ops,items,evidence,scan,folder)
        # Promotion is possible only from a complete transaction. Re-read the materialized
        # local file independently; an incomplete subset never receives a board verdict.
        if local and set(local)==set(ops):
            local_state=read(folder/"local")
            rebuilt=bool(local_state==state and verified(data,local_state,local)
                         and check_items(data,local_state,local,proof)==items)
            if not rebuilt:
                reasons.append("local reconstruction mismatch")
            else:
                state=local_state
        elif not any(s.startswith("lost:") for s in ops):
            reasons.append("partial transaction remains")
        record(folder,state,"selected")
        audit=cf_audit.inspect(data,state)
        if panel.conflicts(proof):
            reasons.append("remaining exact nominal mismatch")
        if not exact:
            reasons.append("unproven inferred value")
        barriers=set(base["barriers"])-{"conflicting component identities"}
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
        reasons.extend(barriers)
        for veto in audit["veto"]:
            ok=bool(inferred and exact and veto in {"unresolved capacitor alternatives",
                "indistinguishable in network","mixed bank with inferred nominal","multiple inferred nominals"})
            notes.append(dict(site="network",cleared=ok,reason=veto))
            if not ok:
                reasons.append(veto)
        if not reasons and inferred:
            simulations=old.sweep(facts,parts,{ref(s) for s in ops},cache)
            if any(not t["complete"] or t["violation"] for t in simulations):
                reasons.append("electrical verification failed")
    same=bool(base["preview"] and state==source)
    offered=bool(ops and (not reasons or (same and base["proposal"])))
    plan=dict(base,preview=bool(ops),proposal=offered,edits=ops,
              claims=sorted(claims),steps=base["steps"]+steps,barriers=sorted(set(reasons)))
    return dict(plan=plan,scan=first,finalScan=scan,proofs=proof,individual=items,audit=audit,
                exact=exact,arbitration=notes,local=local,landing=landing,rebuilt=rebuilt,
                originalOrder=cards,afterOrder=final_cards,suggestions=sorted(set(weak+advice)-claims),
                simulations=len(simulations))
