"""Repair only a damaged pair. Compare af2abc8, a reinspection veto, and independent arbitration."""
from copy import deepcopy
from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction
from trial_inputs import analyze,check,read,save,sha,obj,check_inputs
from single_run import checked,origin
from joint_scan import gate,marked,old
from analysis_cache import read_only_job
from reaudit import verify_delta
from cycle import ref,unresolved
import release_run as previous
import joint_release as joint
import device_limits as dl
import device_panel as panel
import chain
import cf_audit
import independent_scan as scan
import new_geometry

PATHS={"A":"joint/selected","B":"joint/selected","C":"current"}


def extra_value(data,start,ops,baseline,estimates,cache):
    """Require matched terminal roles, three independent channels and the masked prior."""
    from order_release import selection
    stats = scan.census(start,estimates)
    targets = stats["targets"]
    if len(targets)!=1 or any(s.startswith(("common:","lost:")) for s in ops):
        return
    r,q = next(iter(targets.items()))
    site = "common:"+r
    if set(stats["alerts"])!={site} or r in {ref(s) for s in ops}:
        return
    branch = baseline["proofs"].get(r,{})
    if branch.get("block") or branch.get("unique") or r in baseline["afterOrder"]:
        return
    if any(x.get("site")==site and not x.get("cleared") for x in baseline["arbitration"]):
        return
    if selection(start).get(r,q)!=q:
        return
    facts,parts,doc = analyze(start)
    if any(not (t:=dl.rated(parts[r][k],r[0])) or t[1] is not None for k in ("sch","pcb")):
        return
    state = gate.assemble(doc,{site:marked(Fraction(str(q)),r[0])},None)
    all_ops = ops+[site]
    facts,parts,_ = analyze(state)
    if (dl.value(parts[r])!=q or scan.neighbors(facts,parts).get(r)!=q
            or not joint.verified(data,state,all_ops) or not joint.verified(start,state,[site])
            or verify_delta(data,state,all_ops) or scan.census(state,estimates)["alerts"]):
        return
    audit = cf_audit.inspect(data,state)
    safe = not audit["veto"] and not any(unresolved(state)[:2])
    sweeps = old.sweep(facts,parts,{ref(s) for s in all_ops},cache) if safe else []
    guarded = bool(sweeps and all(s["complete"] and not s["violation"] for s in sweeps))
    return state,site,guarded,len(sweeps)


def advance(data,start,prior,base,folder,cache,estimates):
    current = deepcopy(base)
    p = current["plan"]
    ops = list(p["edits"])
    addon = dict(candidates=0,materialized=False,alternatives=0)
    state = start
    if not any(s.startswith("lost:") for s in ops):
        if not ops or (base["rebuilt"] and joint.verified(data,start,ops)):
            changed = extra_value(data,start,ops,base,estimates,cache)
            if changed:
                state,site,safe,n = changed
                current["simulations"]+=n
                p["preview"]=True
                p["edits"]=ops+[site]
                p["steps"].append(dict(site=site,cause="independent channels",accepted=True))
                current["rebuilt"]=False
                allowed = {"extreme masked discrepancy","pending input alarm","unresolved original alert",
                           "remaining electrical evidence","unresolved input claim"}
                blocks = set(p["barriers"])-allowed
                if set(p["claims"])-set(p["edits"]) or not safe:
                    blocks.add("channel proof needs confirmation")
                if not blocks:
                    gate.snapshot(folder/"channel",state)
                    check(read(folder/"channel")==state,"channel materialization")
                    current["channel"]=True
                p.update(proposal=not blocks,barriers=sorted(blocks))
            elif not base["landing"].get("candidateCount"):
                extra,addon = new_geometry.propose(start)
                if extra:
                    r = addon["ref"]
                    site = "lost:"+r
                    check(new_geometry.verified(start,extra) and not verify_delta(data,extra,ops+[site]),
                          "unexpected component change")
                    p.update(edits=ops+[site],preview=True,proposal=False,
                             barriers=sorted(set(p["barriers"])|{"inferred placement needs confirmation"}))
                    p["steps"].append(dict(site=site,cause="unused library footprint",accepted=True))
                    current["landing"]=dict(ref=r,reason=addon["role"],unique=False,
                         geometry="unused library",nominal="conditional",candidateCount=addon["alternatives"],
                         drilled=addon["drilled"],returnOutline=addon["plane"],inverse=True)
                    current["rebuilt"]=False
                    state=extra
    if p["preview"]:
        gate.snapshot(folder/"current",state)
        check(read(folder/"current")==state,"changed preview")
    return current,state,addon


def prepare_case(data,prior,folder,cache):
    baseline=previous.prepare_case(data,prior,folder,cache)["C"]
    estimates=scan.estimates(prior["wide"])
    entry=scan.census(data,estimates)
    start=read(folder/PATHS["A"]) if baseline["plan"]["preview"] else data
    exit_a=scan.census(start,estimates) if start!=data else entry
    current,state,addon=advance(data,start,prior,baseline,folder,cache,estimates)
    final=scan.census(state,estimates) if state!=start else exit_a
    arm_b=deepcopy(baseline)
    claims,advice=scan.display(baseline,entry)
    if addon.get("materialized") and addon["basis"] in ("interior","first"):
        claims=sorted(set(claims)|{"lost:"+addon["ref"]})
    for arm in (arm_b,current):
        arm["plan"]["claims"]=claims
        arm["suggestions"]=advice
    requests={}
    mapping={}
    for name,entry_arm in zip("ABC",(baseline,arm_b,current)):
        plan=entry_arm["plan"]
        if plan["proposal"] and not plan["barriers"]:
            raw,_=chain.inspection(read(folder/PATHS[name]))
            h=sha(raw)
            ticket="review"+h[:24]
            path=folder/ticket
            if not path.exists():
                path.write_bytes(raw)
            check(path.read_bytes()==raw,"review collision")
            requests[ticket]=h
            mapping[name]=ticket
    return dict(A=baseline,B=arm_b,C=current,requests=requests,mapping=mapping,
                decoded=previous.view_order.inspect(data),probe=prior["sites"],inputDevices=len(prior["wide"]),
                estimates=estimates,entry=entry,afterA=exit_a,exit=final,extension=addon)


def arbitration(data,state,branch,reply,verification,old_authority,old_reasons):
    """A model abstention can only be cleared for a pure, independently proved contact repair."""
    reasons=set(old_reasons)
    if verification["alerts"]:
        reasons.add("independent residual")
    if old_authority:
        return scan.decision(verification,True),sorted(reasons),"verified" if not reasons else "veto"
    if (reasons!={"inconclusive second opinion"} or not chain.valid(reply)
            or reply.get("uncertain") is not True):
        return False,sorted(reasons),"withheld"
    edits=branch["plan"]["edits"]
    _,board=chain.inspection(state)
    if (not edits or not all(s.startswith("open:") for s in edits)
            or board["unsafe"] or board["uncertainSlot"] or chain.verdict(board,reply)["sites"]
            or not branch["rebuilt"] or verification["assessed"]!=verification["passives"]
            or not joint.verified(data,state,edits) or cf_audit.inspect(data,state)["veto"]):
        return False,sorted(reasons),"withheld"
    return True,[],"contact verified"


def adjudicate(root,key,jobs):
    folder=root/"loops"/key
    case=obj(folder/"case.json")
    data=checked(root,key)
    check(set(jobs)==set(case["requests"]),"review inventory")
    output=root/"loop-verdicts"
    result={}
    for name,path in PATHS.items():
        branch=case[name]
        plan=branch["plan"]
        state=read(folder/path) if plan["preview"] else data
        reply=None
        if name in case["mapping"]:
            ticket=case["mapping"][name]
            check(chain.inspection(state)[0]==(folder/ticket).read_bytes(),"review drift")
            reply=jobs[ticket]["answer"]
        audit="baseline"
        if name=="A":
            accept,reasons,notes=previous.inspect_joint(data,folder,branch,reply)
        else:
            v=scan.census(state,case["estimates"])
            check(v==case["exit" if name=="C" else "afterA"],"independent re-read drift")
            notes=result["A"]["notes"]
            approved=result["A"]["accepted"]
            reasons=result["A"]["reasons"]
            if name=="B":
                accept=scan.decision(v,approved)
                reasons=sorted(set(reasons)|({"independent residual"} if v["alerts"] else set()))
            elif branch.get("channel"):
                check(state==read(folder/"channel") and joint.verified(data,state,plan["edits"]),
                      "channel inverse drift")
                _,board=chain.inspection(state)
                accept=bool(scan.decision(v,True) and not chain.verdict(board,reply)["stop"])
                reasons=[] if accept else ["unresolved channel evidence"]
                audit="new channel"
            elif case["extension"]["materialized"] or state!=(
                    read(folder/PATHS["A"]) if case["A"]["plan"]["preview"] else data):
                accept,reasons,audit=False,plan["barriers"],"preview only"
            else:
                accept,reasons,audit=arbitration(data,state,branch,reply,v,approved,reasons)
        result[name]=dict(accepted=accept,reasons=reasons,notes=notes,
                          reviewed=name in case["mapping"],audit=audit)
        if accept:
            check(name in case['mapping'] and plan["proposal"] and not reasons,"unreviewed promotion")
            (output/key).mkdir(exist_ok=True)
            final=output/key/name
            if not final.exists():
                gate.snapshot(final,state)
            check(read(final)==state,"changed promotion")
    dest=output/(key+".json")
    if not dest.exists():
        save(dest,result)
    check(obj(dest)==result,"verdict drift")


def run_one(root,key,replies):
    folder=root/"loops"/key
    if (folder/"case.json").exists():
        return
    if folder.exists():
        # Preserve an interrupted, unsealed attempt outside the active transaction.
        from uuid import uuid4
        archive=root/"abandoned"
        archive.mkdir(exist_ok=True)
        folder.rename(archive/(key+"-"+uuid4().hex))
    folder.mkdir()
    data=checked(root,key)
    prior=origin(data,replies)
    cache=root/"loop-physics"
    with read_only_job():
        result=prepare_case(data,prior,folder,cache)
    save(folder/"case.json",result)


def prepare(root,jobs):
    keys=check_inputs(root)["jobs"]
    check(set(keys)==set(jobs),"job inventory")
    (root/"loops").mkdir(exist_ok=True)
    with ProcessPoolExecutor(max_workers=5) as pool:
        tasks=[pool.submit(run_one,root,k,jobs[k]) for k in sorted(jobs)]
        for i,f in enumerate(tasks,1):
            f.result()
            if i%24==0:
                print("offline",i,flush=True)


def finish(root,jobs):
    (root/"loop-verdicts").mkdir(exist_ok=True)
    with ProcessPoolExecutor(max_workers=4) as pool:
        pending=[pool.submit(adjudicate,root,k,v) for k,v in sorted(jobs.items())]
        for i,task in enumerate(pending,1):
            task.result()
            if i%48==0:
                print("decisions",i,flush=True)
