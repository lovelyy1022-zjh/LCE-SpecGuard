"""Compare one inspection, randomized reinspection, and untouched-branch verification."""
from concurrent.futures import ProcessPoolExecutor
from copy import deepcopy
from fractions import Fraction
from nominal_inputs import check_inputs,check,save,sha,read,obj,analyze
from single_run import checked,origin
from joint_scan import gate,marked,old
from analysis_cache import read_only_job
from cycle import ref
from catalogue import fitted
import batch_run as prior
import joint_release as joint
import independent_scan as scan
import chain
import cf_audit
import objection
import nominal_check as nominal

PATHS={"A":"candidate","B":"candidate","C":"upgraded"}


def attempt(before,start,c,report,cache):
    plan=c["plan"]
    ops=plan["edits"]
    if (c.get("purchase") or len(report["alarms"])!=1 or (ops and not plan["proposal"])
            or any(s.startswith(("lost:","common:")) for s in ops)):
        return start
    site=report["alarms"][0]
    r=ref(site)
    row=report["rows"][r]
    q=row["expected"]
    if (r in {ref(s) for s in ops} or not q or not row["supported"] or
            fitted.recover(start).get(r)!=q or set(plan["claims"])-set(ops)-{site}):
        return start
    proof=c["proofs"].get(r,{})
    if proof.get("block") or proof.get("conflict") or (proof.get("unique") and proof["q"]!=q):
        return start
    edits=ops+[site]
    state=gate.assemble(analyze(start)[2],{site:marked(Fraction(str(q)),r[0])},None)
    if (not fitted.verify(state,r,q) or not joint.verified(start,state,[site]) or
            not joint.verified(before,state,edits) or cf_audit.inspect(before,state)["veto"]):
        return start
    facts,parts,_=analyze(state)
    sims=old.sweep(facts,parts,{ref(s) for s in edits},cache)
    constrained=any(x["ref"]==r and x["constrained"] for x in sims)
    safe=constrained and all(x["complete"] and not x["violation"] for x in sims)
    blocks=set(plan["barriers"])-{"extreme masked discrepancy","pending input alarm",
        "unresolved original alert","remaining electrical evidence","unresolved input claim"}
    if not safe:
        blocks.add("no complete operating proof")
    c["simulations"]+=len(sims)
    c.update(purchase=site,expanded=True,rebuilt=False,operating=safe)
    plan.update(edits=edits,preview=True,proposal=not blocks,barriers=sorted(blocks))
    plan["steps"].append(dict(site=site,cause="fitted part with independent selection",accepted=True))
    return state


def prepare_case(data,initial,folder,cache):
    previous=prior.prepare_case(data,initial,folder,cache)
    a=previous["C"]
    c=deepcopy(a)
    entry=nominal.inspect(data)
    c["plan"]["claims"]=sorted(set(c["plan"]["claims"])|set(entry["alarms"]))
    start=read(folder/"candidate") if a["plan"]["preview"] else data
    state=attempt(data,start,c,entry,cache)
    if c["plan"]["preview"]:
        gate.snapshot(folder/"upgraded",state)
        check(read(folder/"upgraded")==state,"preview changed")
    requests={}
    mapping={}
    for k,branch,pair in zip("ABC",(a,a,c),(start,start,state)):
        p=branch["plan"]
        if not p["proposal"] or p["barriers"]:
            continue
        raw,_=chain.inspection(pair)
        ticket="review"+sha(raw)[:24]
        dest=folder/ticket
        if not dest.exists():
            dest.write_bytes(raw)
        check(dest.read_bytes()==raw,"duplicate ticket")
        requests[ticket]=sha(raw)
        mapping[k]=ticket
    return dict(A=a,B=a,C=c,requests=requests,mapping=mapping,estimates=previous["estimates"],
                entry=previous["entry"],pre=entry,orders=previous["orders"],extension=previous["extension"])


def assess(data,state,branch,reply,inventory):
    if not branch.get("expanded"):
        return objection.resolve(data,state,branch,reply,inventory)
    site=branch["purchase"]
    r=ref(site)
    q=fitted.recover(data).get(r)
    ops=branch["plan"]["edits"]
    reasons=set(branch["plan"]["barriers"])
    if (not q or not branch["operating"] or not fitted.verify(state,r,q) or
            not joint.verified(data,state,ops) or cf_audit.inspect(data,state)["veto"]):
        reasons.add("unproved fitted replacement")
    if inventory["alerts"] or chain.verdict(chain.inspection(state)[1],reply)["stop"]:
        reasons.add("outstanding secondary concern")
    checks=joint.check_items(data,state,ops,branch["proofs"])
    if {x["site"] for x in checks if x["ok"] and x["site"]!=site}!=set(ops)-{site}:
        reasons.add("other edit lacks proof")
    return not reasons,sorted(reasons),[]


def adjudicate(root,key,jobs):
    folder=root/"loops"/key
    case=obj(folder/"case.json")
    data=checked(root,key)
    check(set(jobs)==set(case["requests"]),"review inventory")
    results={}
    output=root/"loop-verdicts"
    reopened={}
    for k,path in PATHS.items():
        branch=case[k]
        plan=branch["plan"]
        ticket=case["mapping"].get(k)
        notes=[]
        reasons=set(plan["barriers"])
        accepted=False
        independent=None
        if ticket:
            pair=read(folder/path)
            raw=chain.inspection(pair)[0]
            check(raw==(folder/ticket).read_bytes(),"projection drift")
            if ticket not in reopened:
                reopened[ticket]=(pair,scan.census(pair,case["estimates"]))
            state,inventory=reopened[ticket]
            # Identical model input does not imply identical physical drawings.
            if pair!=state:
                inventory=scan.census(pair,case["estimates"])
            receipt=jobs[ticket]
            for side in (["first"] if k=="A" else ["first","second"]):
                ok,denials,detail=assess(data,pair,branch,receipt[side]["answer"],inventory)
                if not ok:
                    reasons.update(denials or ["unconfirmed inspection"])
                notes.extend(dict(n,order=side) for n in detail)
            if k=="C":
                after=nominal.inspect(pair)
                independent=nominal.unchanged(case["pre"],after,plan["edits"])
                reasons.update(independent["holds"])
                if after["alarms"]:
                    reasons.add("unresolved independent mismatch")
                if after["watch"]:
                    reasons.add("unresolved masked evidence")
            accepted=not reasons
            if accepted:
                check(plan["proposal"] and joint.verified(data,pair,plan["edits"]),"unverified write")
                final=output/key/k
                final.parent.mkdir(exist_ok=True)
                if not final.exists():
                    gate.snapshot(final,pair)
                check(read(final)==pair,"committed copy differs")
        results[k]=dict(accepted=accepted,reasons=sorted(reasons),reviewed=bool(ticket),
                        notes=notes,unchanged=independent)
    dest=output/(key+".json")
    if not dest.exists():
        save(dest,results)
    check(obj(dest)==results,"decision drift")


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
    initial=origin(data,replies)
    cache=root/"loop-physics"
    with read_only_job():
        result=prepare_case(data,initial,folder,cache)
    save(folder/"case.json",result)


def prepare(root,jobs):
    keys=check_inputs(root)["jobs"]
    check(set(keys)==set(jobs),"job inventory")
    (root/"loops").mkdir(exist_ok=True)
    with ProcessPoolExecutor(max_workers=4) as pool:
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
