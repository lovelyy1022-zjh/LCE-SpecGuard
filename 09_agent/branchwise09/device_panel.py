"""Component-level arbitration without original designs or injection labels."""
from fractions import Fraction
import re

from branch_inputs import analyze,check,read
from cycle import ref,unresolved
from joint_scan import gate,marked,old
import after_check
import cf_audit
import coupled
import device_limits as dl
import nominal_proof
import untouched


def certified(row,p):
    return bool(row and row["unique"] and not row["conflict"] and row["q"] and
                dl.value(p)==row["q"])


def scan(before,state,wide):
    result=untouched.inspect(before,state,wide)
    return dict(scanned=result["scanned"],alerts=[
        dict(site=a["site"],reason=a["reason"],block=bool(a["block"]))
        for a in result["alerts"]])


def blockers(scan):
    return sorted({a["reason"] for a in scan["alerts"] if a["block"]})


def alarms(scan):
    return {a["site"] or "unlocated:vacancy" for a in scan["alerts"] if a["block"]}


def evidence(state,prior):
    rows=nominal_proof.infer_all(state,prior["wide"],prior["trials"])
    return {r:{key:m[key] for key in ("unique","conflict","q","reason","evidence")}
            for r,m in rows.items() if m["unique"] or m["conflict"] or m.get("evidence")
            or m["reason"] in ("incompatible specifications","ordering code and package disagree",
                              "conflicting part identities","operating evidence disagrees")}


def conflicts(rows):
    return {"common:"+r for r,t in rows.items() if t["conflict"] and t["unique"]}


def inspect_edits(before,after,edits,proofs):
    """Require an actual semantic change at every declared item, then invert the set."""
    original=analyze(before)[1]
    current=analyze(after)[1]
    valid=coupled.valid(before,after,edits)
    results=[]
    for site in edits:
        r=ref(site)
        p=current.get(r)
        src=original.get(r)
        ok=valid and p is not None and dl.joined(p)
        code=site.split(":",1)[0]
        if ok and code=="open":
            pad=site.split(".",1)[1]
            x=src and src["pads"].get(pad)
            ok=bool(x and not x[1] and p["pads"].get(pad)==(x[0],[x[0]]))
            why="mapped contact reconnected"
        elif ok and code=="value":
            target=dl.rated(src["sch"],r[0])
            ok=bool(target and target!=dl.rated(src["pcb"],r[0]) and target==dl.rated(p["pcb"],r[0]))
            why="unchanged schematic value restored"
        elif ok and code in ("common","lost"):
            ok=bool((code=="lost" and not src) or (code=="common" and src and
                all(dl.rated(src[k],r[0])!=dl.rated(p[k],r[0]) for k in ("sch","pcb"))))
            why="independent nominal" if certified(proofs.get(r),p) else "prior nominal requires review"
        else:
            ok=False
            why="invalid declared edit"
        if proofs.get(r,{}).get("conflict"):
            ok=False
        results.append(dict(site=site,ok=bool(ok),reason=why if ok else "failed component inspection"))
    return results


def repair(data,state,ops,prior,folder,proofs):
    """Apply one exact, non-circular correction at a time. Recompute the solution after every edit."""
    actions=list(ops)
    steps=[]
    refused=[]
    attempted=set()
    for n in range(6):
        keys=sorted(conflicts(proofs)-attempted)
        if not keys:
            break
        site=keys[0]
        r=ref(site)
        attempted.add(site)
        _,parts,doc=analyze(state)
        p=parts[r]
        q=proofs[r]["q"]
        if not q or not dl.joined(p) or any(
            not (m:=dl.rated(p[k],r[0])) or m[1] is not None for k in ("sch","pcb")):
            refused.append("rating or connection unresolved")
            continue
        if any(s.startswith(("value:","open:")) and ref(s)==r for s in ops):
            refused.append("other change on same component")
            continue
        text=marked(Fraction(str(q)),r[0])
        trial=gate.assemble(doc,{site:text},None)
        saved=gate.snapshot(folder/("nominal-%02d"%n),trial)
        newproof=evidence(saved,prior)
        target=analyze(saved)[1].get(r)
        change=list(actions)
        if site not in change and "lost:"+r not in change:
            change.append(site)
        ok=bool(target and certified(newproof.get(r),target) and
            coupled.valid(state,saved,[site]) and coupled.valid(data,saved,change)
            and not (conflicts(newproof)-conflicts(proofs)))
        residual,pending,_=unresolved(saved)
        ok=bool(ok and site not in residual and not (residual-unresolved(state)[0]))
        steps.append(dict(site=site,cause="unique nominal proof",accepted=ok,
                          residual=sorted(residual),pending=bool(pending)))
        if ok:
            state,proofs,actions=saved,newproof,change
        else:
            check(gate.snapshot(folder/("rollback-%02d"%n),state)==state,"rollback mismatch")
            refused.append("nominal inverse failed")
    if conflicts(proofs):
        refused.append("unresolved nominal conflict")
    return state,actions,proofs,steps,refused


def prepare(data,prior,upstream,folder,cache):
    base=upstream["B"]
    source=read(folder/"extended") if base["preview"] else data
    baseline_scan=scan(data,source,prior["wide"])
    claims=set(base["claims"])|alarms(baseline_scan)
    proof=evidence(source,prior)
    suspects=conflicts(proof)
    state,edits,proof,steps,stop=repair(data,source,base["edits"],prior,folder,proof)
    same=bool(base["preview"] and source==state)
    examined=scan(data,state,prior["wide"]) if state!=source else baseline_scan
    alerts=claims|suspects|alarms(examined)
    preview=bool(edits)
    individual=[]
    audit=None
    if preview:
        check(gate.snapshot(folder/"examined",state)==state,"examined bytes drift")
        individual=inspect_edits(data,state,edits,proof)
        audit=cf_audit.inspect(data,state)
        if not all(x["ok"] for x in individual):
            stop.append("unverified edit")
    facts,parts,_=analyze(state)
    # No new inferred nominal may be approved merely because a model liked the preview.
    inferred={ref(s) for s in edits if s.startswith(("lost:","common:"))}
    exact=all(r in parts and certified(proof.get(r),parts[r]) for r in inferred)
    unresolved_reasons=list(base["barriers"])
    if preview and (not same or (inferred and exact)):
        allowed={"remaining electrical evidence","unresolved original alert"}
        if exact:
            allowed.update({"conditional nominal","assumptions only"})
        unresolved_reasons=[s for s in unresolved_reasons if s not in allowed]
        left,hold,_=unresolved(state)
        if left or hold:
            unresolved_reasons.append("residual after joint rewrite")
        outstanding=alerts-set(edits)
        if any(s.startswith("lost:") for s in edits) and len([s for s in outstanding if s.startswith("lost:")])==1:
            outstanding={s for s in outstanding if not s.startswith("lost:")}
        if outstanding:
            unresolved_reasons.append("unresolved input claim")
        unresolved_reasons.extend(after_check.review(data,state,prior["wide"])[0])
        if not exact:
            unresolved_reasons.append("unsupported inferred value")
        if not unresolved_reasons:
            sims=old.sweep(facts,parts,{ref(s) for s in edits},cache)
            if any(not item["complete"] or item["violation"] for item in sims):
                unresolved_reasons.append("counterfactual circuit check")
    stop.extend(unresolved_reasons)
    stop.extend(blockers(examined))
    if any(x["reason"] in ("incompatible specifications","conflicting part identities")
           for x in proof.values()):
        stop.append("conflicting component identities")
    # Keep the previous candidate in the denominator even if the new scan vetoes it.
    offered=bool(preview and ((same and base["proposal"]) or not stop))
    fresh=bool(offered and not (same and base["proposal"]))
    plan=dict(base,steps=base["steps"]+steps,claims=sorted(alerts),edits=edits,
              preview=preview,same=same and base["same"],proposal=offered,
              barriers=sorted(set(stop)))
    return dict(plan=plan,claims=sorted(claims),guards=blockers(baseline_scan),scan=baseline_scan,
                finalScan=examined,proofs=proof,individual=individual,audit=audit,exact=exact,
                sameCandidate=same,fresh=fresh)


def isolated(p,affected):
    return all(dl.ground(n) or dl.power(n) or n.upper() in ("VCC","VDD","VBUS","VIN")
               for n in dl.wires(p)&affected)


def arbitrate(before,after,ops,dissent,proofs,measurements):
    """Apply local rebuttal only to the objection actually raised. Unknown objections stay open."""
    previous=analyze(before)[1]
    current=analyze(after)[1]
    touched={ref(s) for s in ops}
    affected={n for r in touched if r in current for n in dl.wires(current[r])}
    outcomes=[]
    for item in dissent:
        if item["cleared"]:
            continue
        tag,_,r=item["site"].partition(":")
        p=current.get(r)
        ok=False
        why="insufficient independent support"
        if tag in ("check","common") and p and dl.joined(p):
            if certified(proofs.get(r),p):
                ok=True
                why="independent nominal verified"
            elif (tag=="check" and r not in touched and previous.get(r)==p and p["sch"] and
                  p["sch"]==p["pcb"] and isolated(p,affected)):
                # An opaque literal is not positive evidence about its nominal.
                # It can only dismiss a parse objection about an unrelated branch.
                ok=not (item["evidence"].get("conflicts") or item["evidence"].get("asymmetric"))
                why="preserved marking on separate branch" if ok else "contradictory marking"
        elif tag=="uncertain":
            e=item["evidence"]
            unresolved=e.get("unresolved",[])
            ok=bool(e.get("operating") and not e.get("conflicts") and touched and
                    not touched.intersection(unresolved) and measurements["skipped"]==0 and
                    all(r in current and dl.joined(current[r]) and
                        (certified(proofs.get(r),current[r]) or (
                         previous.get(r)==current[r] and isolated(current[r],affected)))
                        for r in unresolved))
            why="uncertainty isolated to preserved branches" if ok else "unbounded operating uncertainty"
        outcomes.append(dict(site=item["site"],cleared=bool(ok),reason=why))
    return outcomes


def decide(data,folder,original,upstream,status,previous,fresh):
    plan=status["plan"]
    a=previous["C"]
    b=bool(a and not status["guards"])
    reasons=list(plan["barriers"])
    objections=[]
    if plan["proposal"]:
        state=read(folder/"examined")
        check(cf_audit.inspect(data,state)==status["audit"],"counterfactual rerun drift")
        check(inspect_edits(data,state,plan["edits"],status["proofs"])==status["individual"],
              "item reinspection drift")
        if status["fresh"]:
            if fresh is None or fresh["stop"]:
                reasons.append("new blind audit not cleared")
        elif not previous["B"]:
            if not plan["same"] or not original["dissent"] or original["checks"].get("veto"):
                reasons.append("prior file or operating veto")
            else:
                objections=arbitrate(data,state,plan["edits"],original["dissent"],status["proofs"],status["audit"])
                if not objections or not all(x["cleared"] for x in objections):
                    reasons.append("specific objection retained")
                if not status["exact"]:
                    reasons.append("unproven target")
                if upstream["B"]["guards"]:
                    reasons.append("prior electrical objection")
        for veto in status["audit"]["veto"]:
            # A prior bank warning can only be discharged with independent nominal evidence.
            ok=bool(status["exact"] and veto in ("mixed bank with inferred nominal",
                     "unresolved capacitor alternatives","indistinguishable in network"))
            objections.append(dict(site="network",cleared=ok,reason=veto))
            if not ok:
                reasons.append(veto)
    return dict(A=a,B=b,C=bool(plan["proposal"] and not reasons),
                barriers=sorted(set(reasons)),arbitration=objections)
