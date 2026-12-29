"""Reopen and adjudicate each proposal in isolation. The solver never loads the answer key."""
from concurrent.futures import ProcessPoolExecutor
from copy import deepcopy
from fractions import Fraction
from batch_inputs import check_inputs,check,save,sha,read,obj,analyze
from single_run import checked,origin
from joint_scan import gate,marked,old
from analysis_cache import read_only_job
from reaudit import verify_delta
from cycle import ref
from evidence import part_evidence as evidence
import joint_release as joint
import trial_run as prior
import independent_scan as scan
import chain
import cf_audit
import objection

PATHS={"A":"current","B":"current","C":"candidate"}


def add_order(data,start,branch,orders,cache):
    plan=branch["plan"]
    ops=plan["edits"]
    if len(orders)!=1 or (ops and (not plan["proposal"] or not branch["rebuilt"])):
        return start
    r,q=next(iter(orders.items()))
    if not q or r in {ref(s) for s in ops} or not evidence.recover(start).get(r)==q:
        return start
    if any(s.startswith(("lost:","common:")) for s in ops):
        return start
    site="common:"+r
    proof=branch["proofs"].get(r,{})
    if (proof.get("block") or proof.get("conflict") or (proof.get("unique") and proof["q"]!=q)
            or (set(plan["claims"])-{site}-set(ops))):
        return start
    edits=ops+[site]
    state=gate.assemble(analyze(start)[2],{site:marked(Fraction(str(q)),r[0])},None)
    if (not evidence.verify(state,r,q) or verify_delta(data,state,edits)
            or not joint.verified(start,state,[site]) or not joint.verified(data,state,edits)
            or cf_audit.inspect(data,state)["veto"]):
        return start
    facts,parts,_=analyze(state)
    sweeps=old.sweep(facts,parts,{ref(s) for s in edits},cache)
    guarded=any(x["ref"]==r and x["constrained"] for x in sweeps) and all(
        x["complete"] and not x["violation"] for x in sweeps)
    allowed={"extreme masked discrepancy","pending input alarm","unresolved original alert",
             "remaining electrical evidence","unresolved input claim"}
    blocks=set(plan["barriers"])-allowed
    if not evidence.inspect(data,r).get(r,{}).get("selected"):
        blocks.add("no independent selection")
    if not guarded:
        blocks.add("operating point unproved")
    branch["simulations"]+=len(sweeps)
    plan.update(edits=edits,preview=True,proposal=not blocks,barriers=sorted(blocks))
    plan["steps"].append(dict(site=site,cause="fitted order and footprint",accepted=True))
    branch.update(purchase=site,operating=guarded,rebuilt=False)
    return state


def prepare_case(data,initial,folder,cache):
    result=prior.prepare_case(data,initial,folder,cache)
    a=result["C"]
    b=deepcopy(a)
    gaps=objection.rank(result["entry"])-set(result["A"]["plan"]["claims"])
    b["plan"]["claims"]=sorted(set(b["plan"]["claims"])-gaps)
    b["suggestions"]=sorted(set(b["suggestions"])|gaps)
    c=deepcopy(b)
    orders=evidence.recover(data)
    new={"common:"+r for r in orders}
    c["plan"]["claims"]=sorted(set(c["plan"]["claims"])|new)
    start=read(folder/"current") if a["plan"]["preview"] else data
    after=add_order(data,start,c,orders,cache)
    if c["plan"]["preview"]:
        gate.snapshot(folder/"candidate",after)
        check(read(folder/"candidate")==after,"preview roundtrip")
    requests={}
    mapping={}
    for name,branch,state in zip("ABC",(a,b,c),(start,start,after)):
        plan=branch["plan"]
        if plan["proposal"] and not plan["barriers"]:
            raw,_=chain.inspection(state)
            h=sha(raw)
            ticket="review"+h[:24]
            path=folder/ticket
            if not path.exists():
                path.write_bytes(raw)
            check(path.read_bytes()==raw,"review collision")
            requests[ticket]=h
            mapping[name]=ticket
    return dict(A=a,B=b,C=c,original=result["A"],estimates=result["estimates"],
                entry=result["entry"],orders=orders,exit=result["exit"],mapping=mapping,
                requests=requests,extension=result["extension"])


def baseline(data,state,folder,case,answer,inventory):
    branch=case["A"]
    if branch.get("channel"):
        check(state==read(folder/"channel") and joint.verified(data,state,branch["plan"]["edits"]),
              "channel revalidation")
        vote=chain.verdict(chain.inspection(state)[1],answer)
        ok=scan.decision(inventory,True) and not vote["stop"]
        return ok,[] if ok else ["unresolved channel evidence"],[]
    ok,blocks,notes=prior.previous.inspect_joint(data,folder,case["original"],answer)
    ok,blocks,_=prior.arbitration(data,state,branch,answer,inventory,ok,blocks)
    return ok,blocks,notes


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
        accept=False
        reasons=plan["barriers"]
        notes=[]
        if name in case["mapping"]:
            ticket=case["mapping"][name]
            state=read(folder/path)
            check(chain.inspection(state)[0]==(folder/ticket).read_bytes(),"review drift")
            reply=jobs[ticket]["answer"]
            v=scan.census(state,case["estimates"])
            if not branch.get("purchase"):
                check(v==case["exit"],"independent re-read drift")
            if name=="A":
                accept,reasons,notes=baseline(data,state,folder,case,reply,v)
            else:
                accept,reasons,notes=objection.resolve(data,state,branch,reply,v)
            if accept:
                check(plan["proposal"] and not reasons,"unreviewed promotion")
                (output/key).mkdir(exist_ok=True)
                final=output/key/name
                if not final.exists():
                    gate.snapshot(final,state)
                check(read(final)==state,"changed promotion")
        result[name]=dict(accepted=accept,reasons=reasons,notes=notes,reviewed=name in case["mapping"])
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
