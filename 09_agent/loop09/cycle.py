"""Copy-only repair cycles. No scoring, source inventory, clean pairs or prompt access."""
from fractions import Fraction
from loop_inputs import analyze,check,read
from joint_scan import check_pair,gate,marked,old
from field_facts import structural
from reaudit import inspect_input,verify_delta
import after_check
import device_limits
import rebuild
import vacancy


def ref(site):
    return site.split(":",1)[1].split(".",1)[0]


def force(rows):
    targets={}
    for item in rows:
        if item.get("violation") and item.get("supported") and item.get("nominal"):
            targets.setdefault(item["ref"],set()).add(item["nominal"])
    return {"common:"+r:marked(Fraction(str(next(iter(values)))),r[0])
            for r,values in targets.items() if len(values)==1}


def unresolved(data):
    rows=device_limits.scan(data)
    alerts=inspect_input(data,{})
    return (set(alerts["sites"])|set(force(rows)),
            bool(alerts["vacancies"] or alerts["cautions"]),rows)


def changes(data,edits):
    _,parts,_=analyze(data)
    written={}
    added=None
    for site in edits:
        r=ref(site)
        if site.startswith("lost:"):
            check(not added,"multiple additions unsupported")
            added=r
        elif site.startswith("open:"):
            written[site]=parts[r]["pads"][site.split(".",1)[1]][0]
        else:
            written[site]=parts[r]["pcb"]
    return written,added


def confirmed(source,after,edits):
    if not edits or verify_delta(source,after,edits):
        return False
    written,added=changes(after,edits)
    return check_pair(source,after,written,added)["ok"]


def prefix(data,prior,folder):
    """Restore the last saved candidate or independently verify a retained subset."""
    if prior["candidate"]:
        state=read(folder/"candidate")
        ops=[v["site"] for v in prior["checks"] if v["ok"] and not v["rolledBack"]]
        return state,ops
    ops=prior["preview"]
    if ops:
        for sub in ("joint-rechecked","addition","without-addition","joint-branches/retained"):
            if (folder/sub/"board.sch").is_file():
                after=read(folder/sub)
                if confirmed(data,after,ops):
                    return after,list(ops)
    return data,[]


def advance(folder,n,data,after,key):
    """Commit or restore an exact prefix after a single independently read operation."""
    saved=gate.snapshot(folder/("step-%02d"%n),after)
    allowed=confirmed(data,saved,[key])
    before=unresolved(data)
    now=unresolved(saved)
    if not allowed or key in now[0] or now[0]-before[0] or (now[1] and not before[1]):
        undo=gate.snapshot(folder/("rollback-%02d"%n),data)
        check(undo==data,"failed selective rollback")
        return undo,False
    return saved,True


def twin(before,state,wide):
    facts,parts,_=analyze(state)
    if not list(after_check.mirrored(facts,parts)):
        return None,None
    _,patch=after_check.review(before,state,wide)
    if patch is not None:
        _,parts,_=analyze(state)
        _,new,_=analyze(patch)
        delta=["common:"+r for r in parts if parts[r]!=new.get(r)]
        if len(delta)==1:
            return delta[0],patch
    return None,None


def audit_input(data,prior):
    defects,pending,device=unresolved(data)
    claims=set(prior["sites"])|defects
    key,_=twin(data,data,prior["wide"])
    if key:
        claims.add(key)
    return claims,device


def trace_prefix(data,after,ops):
    """Re-execute each accepted prior edit in order, with a fresh residual reading."""
    if not ops:
        return [],None
    written,added=changes(after,ops)
    state=data
    trace=[]
    for key in ops:
        if key.startswith("lost:"):
            next_state=after
        else:
            doc=analyze(state)[2]
            next_state=gate.assemble(doc,{key:written[key]},None)
        ok=confirmed(state,next_state,[key])
        sites,hold,_=unresolved(next_state)
        trace.append(dict(site=key,cause="prior verified prefix",accepted=ok,
                          residual=sorted(sites),pending=hold))
        if not ok:
            return trace,"prefix validation"
        state=next_state
    if state!=after and not check_pair(state,after,{},None)["ok"]:
        return trace,"prefix replay mismatch"
    return trace,None


def challenge(data,start,ops,work):
    """Independently rebuild before borrowing a prior inserted component's identity."""
    if not any(key.startswith("lost:") for key in ops):
        return None
    written,added=changes(start,ops)
    source=gate.assemble(analyze(data)[2],written,None) if written else data
    alt,proof=rebuild.propose(source)
    if alt is None:
        return None
    ref=proof["ref"]
    saved=gate.snapshot(work/"alternative",alt)
    check(confirmed(source,saved,["lost:"+ref]),"invalid alternative")
    old_part=analyze(start)[1][added]
    new_part=analyze(saved)[1][ref]
    same=(device_limits.value(old_part)==device_limits.value(new_part) and
          old_part["pkg"]==new_part["pkg"] and old_part["pads"]==new_part["pads"])
    return dict(proof,agreement=same)


def solve(data,prior,folder,work,cache):
    """Prior checks are reused only for bytes identical to the frozen prior output."""
    wide=prior["wide"]
    start,ops=prefix(data,prior,folder)
    a=bool(prior["candidate"])
    guards=after_check.review(data,start,wide)[0] if a else []
    claimed,device=audit_input(data,prior)
    state=start
    attempted=set(ops)
    prefix_steps,fault=trace_prefix(data,start,ops)
    alternative=challenge(data,start,ops,work)
    steps=[]
    added=any(s.startswith("lost:") for s in ops)
    trace=None
    blockers=[fault] if fault else []
    if alternative and not alternative["agreement"]:
        blockers.append("independent reconstruction differs")
    # Rebuild the local network after each step. Never retry a rejected site.
    for n in range(8):
        facts,parts,doc=analyze(state)
        rules=device_limits.scan(state)
        direct={k:v for k,v in structural(parts).items() if v and k.startswith(("open:","value:"))}
        proposals={**direct,**force(rules)}
        active=[k for k in proposals if k not in attempted]
        order={"open":0,"value":1,"common":2}
        key=min(active,key=lambda k:(order[k.split(":")[0]],k)) if active else None
        if key:
            after=gate.assemble(doc,{key:proposals[key]},None)
            cause="cross-domain" if key in direct else "specified nominal"
        else:
            key,after=twin(data,state,wide)
            cause="symmetric channels"
            if not key and not added and trace is None:
                after,trace=rebuild.propose(state)
                if after is not None:
                    key="lost:"+trace["ref"]
                    cause=trace["basis"]
            if not key or key in attempted:
                break
        attempted.add(key)
        if key.startswith("lost:"):
            # Do not turn an invented designator into a location hit.
            for v in vacancy.scan(state):
                if v["ref"] and v["alarm"] and v["block"]:
                    claimed.add("lost:"+v["ref"])
        else:
            claimed.add(key)
        restored,ok=advance(work,n,state,after,key)
        state=restored
        alerts,hold,_=unresolved(state)
        steps.append(dict(site=key,cause=cause,accepted=ok,residual=sorted(alerts),pending=hold))
        if ok:
            ops.append(key)
            if key.startswith("lost:"):
                added=True
                if not trace["supported"]:
                    blockers.append("assumptions only")
        else:
            blockers.append("reverted step")
    else:
        blockers.append("iteration limit")
    same=a and state==start
    base=dict(guards=guards,claims=sorted(claimed),devices=device,steps=prefix_steps+steps,
              edits=ops,alternative=alternative,priorSteps=len(prefix_steps),
              reconstruction=trace,barriers=blockers,same=same,proposal=False,preview=False)
    if not ops:
        return base
    after=gate.snapshot(work/"retained",state)
    base["preview"]=True
    if not confirmed(data,after,ops):
        blockers.append("combined inverse failed")
    left,hold,rechecked=unresolved(after)
    base["remaining"]=sorted(left)
    base["afterDevices"]=rechecked
    if left or hold:
        blockers.append("remaining electrical evidence")
    blockers.extend(after_check.review(data,after,wide)[0])
    unresolved_claims=claimed-set(ops)
    if added:
        missed=[k for k in unresolved_claims if k.startswith("lost:")]
        if len(missed)==1 and trace and trace.get("inverse"):
            unresolved_claims.discard(missed[0])
    if unresolved_claims:
        blockers.append("unresolved original alert")
    if not same:
        if prior["pending"] and any(s in prior["pending"] for s in
                                   ("unstable joint estimate","incomplete audit")):
            blockers.append("prior analysis incomplete")
        facts,parts,_=analyze(after)
        sims=old.sweep(facts,parts,{ref(s) for s in ops},cache)
        base["simulation"]=dict(groups=len(sims),complete=sum(x["complete"] for x in sims),
                                conditioned=sum(x["constrained"] for x in sims))
        if any(not x["complete"] or x["violation"] for x in sims):
            blockers.append("circuit check")
    # All A candidates remain in the rejection denominator. New partial prefixes do not.
    base["proposal"]=bool(same or not blockers)
    return base
