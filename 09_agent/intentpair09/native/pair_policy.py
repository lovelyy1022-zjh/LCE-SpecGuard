"""Whole dependency groups only. Evidence comes from the visible damaged documents."""
from pair_base import need
from loop_gate import scan,by_ref,tagged,project,own,stable,checks
from arb_gate import seal


def location(action):
    return action["ref"],action["pin"]


def resources(action):
    keys={("device",action["ref"])}
    keys.update(("net",action[k]) for k in ("old","new") if action[k])
    return keys


def frozen(state,report):
    """Collect unresolved repeated aliases. Unsupported ambiguities stop the whole scan."""
    if not report["blocked"]:
        return []
    expected=by_ref(state["sch"]["netlist"]["rows"])
    touched={p["ref"] for p in report["actions"]}
    result=[]
    for part in state["pcb"]["components"]:
        ref=part.get("designator")
        if not ref or ref in touched or not expected[ref]:
            continue
        uid=tagged(state["attrs"],ref).get("uniqueId")
        if not uid or any(p["uniqueId"]!=uid for p in expected[ref]):
            continue
        raw=own(state["pcb"],part)
        pins={str(p["padNumber"]):p.get("net") for p in raw}
        nets={str(p["pinNumber"]):p.get("net") for p in expected[ref]}
        if len(raw)!=len(pins) or len(nets)!=len(expected[ref]):
            continue
        mismatch=[dict(ref=ref,pin=pin,old=pins[pin],new=net) for pin,net in nets.items()
                  if net and pin in pins and pins[pin]!=net]
        if not mismatch:
            continue
        need(len(mismatch)>=2 and all(p["old"] for p in mismatch) and
             len({(p["old"],p["new"]) for p in mismatch})==1,"unexplained ambiguity")
        result.extend(mismatch)
    need(len(result)==report["blocked"],"unclassified objection")
    return sorted(result,key=location)


def partition(actions,objections):
    """Connected components using same device or either endpoint network, transitively."""
    pending=sorted(actions,key=location)
    need(len({location(x) for x in pending})==len(pending),"duplicate target")
    protected=set().union(*(resources(a) for a in objections))
    allowed=[]
    denied=[]
    while pending:
        batch=[pending.pop(0)]
        used=resources(batch[0])
        while True:
            extra=[a for a in pending if resources(a)&used]
            if not extra:
                break
            for a in extra:
                pending.remove(a)
                used.update(resources(a))
                batch.append(a)
        target=denied if protected&used else allowed
        target.append(sorted(batch,key=location))
    priority=lambda group:(len(group),location(group[0]))
    return sorted(allowed,key=priority),sorted(denied,key=priority)


def inspect(state):
    report=scan(state)
    unresolved=frozen(state,report)
    ready,held=partition(report["actions"],unresolved)
    return dict(ready=ready,held=held,objections=unresolved,linked=report["linked"])


def authorize(plan,request,expected):
    if seal(plan)!=expected:
        return "stale"
    keys=[location(a) for a in request]
    if not keys or len(keys)!=len(set(keys)):
        return "overlap"
    if any(a in g for a in request for g in plan["held"]):
        return "quarantined"
    ready=[a for g in plan["ready"] for a in g]
    if any(a not in ready for a in request):
        return "foreign"
    if any(any(a in request for a in g) and not all(a in request for a in g)
           for g in plan["ready"]):
        return "dependent"
    return "allowed"


def challenges(plan):
    """Record rejected requests without opening an editor or making speculative writes."""
    cases=[]
    ready=plan["ready"]
    if ready:
        a=ready[0][0]
        cases.extend([("overlap",[a,a],seal(plan)),("stale",[a],""),
                      ("foreign",[dict(a,new="")],seal(plan))])
    for batch in ready:
        if len(batch)>1:
            cases.append(("dependent",batch[:1],seal(plan)))
    for batch in plan["held"]:
        cases.append(("quarantined",batch,seal(plan)))
    for reason,request,token in cases:
        need(authorize(plan,request,token)==reason,"unexpected request acceptance")
    return [reason for reason,_,_ in cases]


def expected_state(before,actions):
    for action in actions:
        before=project(before,action)
    return before


def reverse(state,actions):
    """Second view of the netlist and physical, component-owned pad primitives."""
    for a in actions:
        ref,pin=location(a)
        reverse_index=state["sch"]["netlist"]["nets"]
        names=[name for name,members in reverse_index.items() for member in members
               if member["designator"]==ref and str(member["pinNumber"])==pin]
        part=tagged(state["pcb"]["components"],ref)
        actual=[x["net"] for x in own(state["pcb"],part) if str(x["padNumber"])==pin]
        need(names==[a["new"]]==actual,"wrong pin or net")


def confirm(before,after,batch):
    prior=inspect(before)
    need(authorize(prior,batch,seal(prior))=="allowed","prohibited edit")
    stable(expected_state(before,batch),after)
    reverse(after,batch)
    remaining=inspect(after)
    expected=dict(prior,ready=[g for g in prior["ready"] if not all(a in batch for a in g)])
    need(remaining==expected,"residual or objection changed")
    need(all(a<=b for a,b in zip(checks(after),checks(before))),"increased violation count")
    return remaining
