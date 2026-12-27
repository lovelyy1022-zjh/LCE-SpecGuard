"""Append verified one-site edits to an immutable A prefix, then re-test the combination."""
from fractions import Fraction

from pair_inputs import analyze, check, read
from joint_scan import gate, marked, resolve, old
from reaudit import verify_delta
import after_check
import circuit_pair
import cycle
import device_limits as dl
import rebuild
import thru
import vacancy


def valid(before,after,ops):
    if verify_delta(before,after,ops):
        return False
    written,added=cycle.changes(after,ops)
    return bool(thru.check_pair(before,after,written,added)["ok"])


def landing(data,prior,slots):
    """Construct a new pair only for a unique, independently witnessed geometry."""
    facts,parts,doc=analyze(data)
    if slots:
        if len(slots)!=1:
            return None,None,None
        slot=slots[0]
        row=circuit_pair.empty(facts,parts,slot,prior)
        candidate,info=thru.propose(data)
        if candidate is None and row["choice"]:
            # A model estimate can enable a preview only.
            candidate,info=thru.propose(data,{slot["kind"]:row["choice"]})
        if candidate and row["choice"] and row["choice"]!=info["q"]:
            info["supported"]=False
        return candidate,info,row
    options=vacancy.slots(doc)
    if len(options)!=1 or not rebuild._witness(data,options[0]):
        return None,None,None
    slot=options[0]
    if slot.get("fixed") or dl.disputed(doc).intersection(slot["nets"]):
        return None,None,None
    row=circuit_pair.empty(facts,parts,slot,prior)
    q=row["choice"]
    ref=rebuild._ref(doc,slot["kind"])
    if not q or not ref:
        return None,None,row
    inserted=resolve([dict(slot,ref=ref)],Fraction(str(q)))
    if not inserted:
        return None,None,row
    copy=gate.assemble(doc,{},inserted)
    if not valid(data,copy,["lost:"+ref]):
        return None,None,row
    info=dict(ref=ref,guess=slot["ref"],q=q,inverse=True,drilled=False,basis="pin and geometry",
              supported=bool(row["supported"] and any(
                  r["supported"] and r.get("nominal")==q and r["ref"]==ref for r in dl.scan(copy))))
    return copy,info,row


def solve(data,prior,attempt,folder,cache):
    state=read(folder/"retained") if attempt["preview"] else data
    steps=list(attempt["steps"])
    ops=list(attempt["edits"])
    done={cycle.ref(s) for s in ops}
    claims=set(attempt["claims"])
    slots=thru.scan(state)
    info=[]
    for s in slots:
        info.append({k:s[k] for k in ("kind","ref","basis","freeEnds","inferredLayout")})
        if s["ref"] and s["freeEnds"]:
            claims.add("lost:"+s["ref"])
    rows=[]
    blocked=[]
    proposal=attempt["proposal"]
    trace=None
    changed=False
    for n in range(5):
        next_step=None
        hypotheses=circuit_pair.assignments(state,prior)
        rows.extend(hypotheses)
        for row in hypotheses:
            r=row["ref"]
            if not row["contradiction"] or not row["supported"]:
                continue
            site="common:"+r
            if r in done:
                blocked.append("inferred value disputed")
                continue
            claims.add(site)
            _,parts,doc=analyze(state)
            if dl.rated(parts[r]["sch"],r[0])[1] is not None:
                blocked.append("rating needs confirmation")
                continue
            q=Fraction(str(row["choice"]))
            patch=gate.assemble(doc,{site:marked(q,r[0])},None)
            next_step=(site,patch,"joint pin and parameter",True)
            break
        if not next_step and not any(k.startswith("lost:") for k in ops):
            patch,trace,row=landing(state,prior,slots)
            if row:
                rows.append(row)
            if patch:
                if trace.get("guess") and trace["guess"][-1].isdigit():
                    claims.add("lost:"+trace["guess"])
                next_step=("lost:"+trace["ref"],patch,"drilled terminals" if trace["drilled"]
                           else "independent paired geometry",trace["supported"])
        if not next_step:
            break
        site,patch,cause,support=next_step
        saved=gate.snapshot(folder/("extra-%d"%n),patch)
        alerts,hold,_=cycle.unresolved(saved)
        ok=valid(state,saved,[site]) and site not in alerts and not (alerts-cycle.unresolved(state)[0])
        steps.append(dict(site=site,cause=cause,accepted=ok,residual=sorted(alerts),pending=hold))
        if not ok:
            check(gate.snapshot(folder/("undo-%d"%n),state)==state,"rollback mismatch")
            blocked.append("step verification")
            break
        if not support:
            blocked.append("conditional nominal")
        ops.append(site)
        done.add(cycle.ref(site))
        state=saved
        changed=True
        slots=thru.scan(state)
    else:
        blocked.append("iteration limit")

    reuse=bool(attempt["preview"] and not changed)
    if slots:
        blocked.append("unresolved drilled vacancy")
    if not changed:
        blocked.extend(attempt["barriers"])
    else:
        # Re-evaluate only open electrical findings. Never clear an inverse
        # failure, incomplete audit, or an assumption-only prefix.
        blocked.extend(b for b in attempt["barriers"] if b not in
                       ("remaining electrical evidence","unresolved original alert"))
        if any(s in prior["pending"] for s in ("unstable joint estimate","incomplete audit")):
            blocked.append("prior analysis incomplete")
        if claims-set(ops)-({"lost:"+trace["guess"]} if trace and trace.get("guess")
                           and "lost:"+trace["ref"] in ops else set()):
            blocked.append("unresolved original alert")
        residual,hold,_=cycle.unresolved(state)
        if residual or hold:
            blocked.append("remaining electrical evidence")
        if not valid(data,state,ops):
            blocked.append("combined inverse failed")
        blocked.extend(after_check.review(data,state,prior["wide"])[0])
        if not blocked:
            facts,parts,_=analyze(state)
            sims=old.sweep(facts,parts,done,cache)
            if any(not x["complete"] or x["violation"] for x in sims):
                blocked.append("circuit check")
        proposal=not blocked
    if ops:
        check(gate.snapshot(folder/"extended",state)==state,"preview mismatch")
    return dict(attempt,claims=sorted(claims),steps=steps,edits=ops,joint=rows,slots=info,
                preview=bool(ops),proposal=proposal,same=bool(reuse and attempt["same"]),
                reuse=reuse,barriers=sorted(set(blocked)),reconstruction=trace or attempt["reconstruction"])
