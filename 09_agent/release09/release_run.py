"""Solve each case from its damaged pair and shared masked estimate. Separate blind reinspection."""
from concurrent.futures import ProcessPoolExecutor
from release_inputs import analyze,check,read,save,sha,obj,check_inputs
from single_run import checked,origin
from joint_scan import gate
import order_release
import cycle
import chain
import coupled
import cf_audit
import device_panel as panel
import selective
import joint_release
import view_order


PATHS={"A":"selected","B":"selected","C":"joint/selected"}


def prepare_case(data,prior,folder,cache):
    first=cycle.solve(data,prior,folder,folder,cache)
    paired=coupled.solve(data,prior,first,folder,cache)
    base=panel.prepare(data,prior,{"B":paired},folder,cache)
    previous=selective.prepare(data,prior,base,folder,cache)
    adjusted=order_release.recalibrate(previous,base)
    (folder/"joint").mkdir()
    current=joint_release.build(data,prior,base,folder/"joint",cache)
    requests={}
    mapping={}
    hashes={}
    for name,entry in zip("ABC",(previous,adjusted,current)):
        plan=entry["plan"]
        if plan["proposal"] and not plan["barriers"]:
            raw,_=chain.inspection(read(folder/PATHS[name]))
            h=sha(raw)
            if h not in hashes:
                ticket="review"+h[:24]
                (folder/ticket).write_bytes(raw)
                requests[ticket]=h
                hashes[h]=ticket
            mapping[name]=hashes[h]
    return dict(A=previous,B=adjusted,C=current,requests=requests,mapping=mapping,
                decoded=view_order.inspect(data),probe=prior["sites"],inputDevices=len(prior["wide"]))


def run_one(root,key,replies):
    folder=root/"loops"/key
    if (folder/"release.json").exists():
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
    from analysis_cache import read_only_job
    with read_only_job():
        result=prepare_case(data,prior,folder,cache)
    save(folder/"release.json",result)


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


def inspect_joint(data,folder,branch,reply):
    plan=branch["plan"]
    reasons=list(plan["barriers"])
    notes=list(branch["arbitration"])
    if plan["proposal"] and not reasons:
        state=read(folder/"joint"/"selected")
        check(joint_release.verified(data,state,plan["edits"]),"replay inverse drift")
        check(cf_audit.inspect(data,state)==branch["audit"],"counterfactual drift")
        check(joint_release.check_items(data,state,plan["edits"],branch["proofs"])==branch["individual"],
              "modified component drift")
        if branch["rebuilt"]:
            check(read(folder/"joint"/"local")==state,"local transaction drift")
        _,scan=chain.inspection(state)
        vote=chain.verdict(scan,reply)
        if not chain.valid(reply) or reply.get("uncertain",True) or scan["unsafe"] or scan["uncertainSlot"]:
            reasons.append("inconclusive second opinion")
        parts=analyze(state)[1]
        for site in vote["sites"]:
            ref=cycle.ref(site)
            proof=branch["proofs"].get(ref)
            precise=bool(site.startswith("common:") and ref in parts and
                         panel.certified(proof,parts[ref]) and not proof.get("block"))
            notes.append(dict(site=site,cleared=precise,reason="exact nominal" if precise else "review conflict"))
            if not precise:
                reasons.append("unresolved independent evidence")
    return bool(plan["proposal"] and not reasons),sorted(set(reasons)),notes


def adjudicate(root,key,jobs):
    folder=root/"loops"/key
    case=obj(folder/"release.json")
    data=checked(root,key)
    check(set(jobs)==set(case["requests"]),"review inventory")
    result={}
    output=root/"loop-verdicts"
    for name,path in PATHS.items():
        branch=case[name]
        plan=branch["plan"]
        review=None
        if name in case["mapping"]:
            ticket=case["mapping"][name]
            raw,_=chain.inspection(read(folder/path))
            check(raw==(folder/ticket).read_bytes(),"review input drift")
            review=jobs[ticket]
        if name=="C":
            accept,reasons,notes=inspect_joint(data,folder,branch,review["answer"] if review else None)
        else:
            old=selective.decide(data,folder,branch,False,review)
            accept,reasons,notes=old["C"],old["barriers"],old["arbitration"]
        result[name]=dict(accepted=accept,reasons=reasons,notes=notes,reviewed=bool(review))
        if accept:
            check(review and plan["proposal"] and not reasons,"unreviewed promotion")
            target=read(folder/path)
            (output/key).mkdir(exist_ok=True)
            final=output/key/name
            if not final.exists():
                gate.snapshot(final,target)
            check(read(final)==target,"changed promotion")
    dest=output/(key+".json")
    if not dest.exists():
        save(dest,result)
    check(obj(dest)==result,"verdict drift")


def finish(root,jobs):
    (root/"loop-verdicts").mkdir(exist_ok=True)
    with ProcessPoolExecutor(max_workers=4) as pool:
        pending=[pool.submit(adjudicate,root,k,v) for k,v in sorted(jobs.items())]
        for i,task in enumerate(pending,1):
            task.result()
            if i%48==0:
                print("decisions",i,flush=True)
