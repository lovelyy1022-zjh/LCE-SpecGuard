"""Only invoked after locking predictions. Read original pairs solely for grading."""
from collections import Counter,defaultdict
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal
from branch_inputs import check_inputs,check,sha,save,obj,read,b
from limit_calls import sol
from branch_flow import confirm,stamp
from grade_new import verdict
from fresh_branch import classes
from role_score import restored
from limit_score import grade as baseline,verify_report
from publish_limits import audit


from pair_score import measure,metrics
from call_pool import check_shared

def report_case(root,r,gold,view,doc,labels):
    k=r["id"]
    folder=root/"loops"/k
    saved=obj(folder/"staged.json")
    branch=obj(folder/"branch.json")
    prior=saved["B"]
    plan=branch["plan"]
    gate=obj(root/"loop-verdicts"/(k+".json"))
    truth=r["truth"]
    lost=next((s[5:] for s in truth if s.startswith("lost:")),None)
    common=[s[7:] for s in truth if s.startswith("common:")]
    flags=labels.get(lost,{})
    def arm(name,stage,path):
        source=folder/path
        candidate=verdict(source,gold,view,truth,stage["preview"])
        offered=stage["proposal"]
        if stage["same"]:
            check(candidate["ok"]==r["candidate"]["ok"],"copy score")
        release=gate[name]
        targets=set(stage["claims"])
        if r["group"]=="residual":
            targets.update(r["rawProbe"])
        good=bool(offered and candidate["ok"] and truth)
        if release:
            result=root/"loop-verdicts"/k/name
            check(offered and not stage["barriers"] and read(result)==read(source),"snapshot")
            check(verdict(result,gold,view,truth,True)==candidate,"promotion drift")
        values=sum(restored(read(source),doc,ref) for ref in common) if stage["preview"] else 0
        return dict(sites=sorted(targets),offered=offered,correct=good,written=release,ok=good and release,
                    preview=stage["preview"],previewOK=candidate["ok"],strict=candidate["strict"],
                    commonPreview=values,commonWritten=values if release else 0,
                    reason=candidate.get("note","")[:100])
    x=arm("A",prior,"extended")
    y=arm("B",dict(prior,claims=branch["claims"]),"extended")
    z=arm("C",plan,"examined")
    same=bool(y["preview"] and z["preview"] and read(folder/"extended")==read(folder/"examined"))
    check(same==branch["sameCandidate"],"same-candidate drift")
    check(y["written"]==bool(x["written"] and not branch["guards"]),"residual veto")
    usage=dict(r["usage"])
    shared={}
    for stage in list(usage):
        if stage=="first":
            continue
        phase="revised" if stage in ("audit","post") else "working"
        owner=check_shared(root,stage,k,(root/phase/k/stage).read_bytes())
        if owner:
            shared[stage]=owner
            del usage[stage]
    for arm_name,req in branch["requests"].items():
        usage["review"+arm_name]=obj(root/"loop-receipts"/(req["ticket"]+".json"))["usage"]
    cf=branch["audit"]
    return dict(id=k,board=r["board"],group=r["group"],kind=r["kind"],truth=truth,
        templateFree=r["templateFree"],noPeer=r["noPeer"],probe=r["rawProbe"],A=x,B=y,C=z,
        through=flags.get("through",False),freeThrough=flags.get("freeThrough",False),
        nonRepeatThrough=bool(flags.get("through") and r["noPeer"]),commonFault=bool(common),
        sameCandidate=same,shared=shared,guards=branch["guards"],barriers=gate["barriers"],
        arbitration=gate["arbitration"],scan=branch["scan"],finalScan=branch["finalScan"],
        proofs=branch["proofs"],individual=branch["individual"],edits=plan["edits"],steps=plan["steps"],
        priorSteps=plan["priorSteps"],preserved=same,devices=plan["devices"],
        rechecked=plan.get("afterDevices",[]),reconstruction=plan["reconstruction"],
        joint=plan["joint"],slots=plan["slots"],cf=cf,preview=plan["preview"],previewOK=z["previewOK"],
        simulation=plan.get("simulation"),usage=usage,bill=sol.cost(list(usage.values()))["usd"])


def board(args):
    root,items,manifest=args
    origin=manifest["cases"][items[0]["id"]]["origin"]
    gold=b._seal_read(root/"truth"/"originals"/origin,manifest["originals"][origin])
    doc=b._parse(gold)
    labels=classes(doc)
    view=b._view(doc)[0]
    check(all(manifest["cases"][r["id"]]["origin"]==origin for r in items),"mixed boards")
    return [report_case(root,r,gold,view,doc,labels) for r in items]


def grade(root):
    confirm(root)
    if not (root/"results.json").exists():
        baseline(root)
    base=obj(root/"results.json")
    verify_report(base)
    evidence=audit(root,base)
    inputs=check_inputs(root)
    raw=(root/"truth"/"manifest.json").read_bytes()
    check(sha(raw)==inputs["seal"],"manifest")
    manifest=obj(root/"truth"/"manifest.json")
    groups=defaultdict(list)
    for row in base["rows"]:
        groups[row["board"]].append(row)
    with ProcessPoolExecutor(max_workers=5) as workers:
        rows=sum(workers.map(board,[(root,g,manifest) for g in groups.values()]),[])
    rows.sort(key=lambda r:r["id"])
    summary=metrics(rows)
    fees=sol.cost([u for r in rows for u in r["usage"].values()])
    check(sum(Decimal(r["bill"]) for r in rows)==Decimal(fees["usd"]),"total")
    stages={k:sol.cost([r["usage"][k] for r in rows if k in r["usage"]])
            for k in sorted({k for r in rows for k in r["usage"]})}
    confirm(root)
    report=dict(model=base["model"],effort=base["effort"],rates=base["rates"],
        fees=fees,stages=stages,rows=rows,summary=summary,spice=base["summary"]["spice"],
        rules=stamp(root),source=inputs["pair"],audit=evidence,revision=base["revision"],
        baseline=base["seal"],seal=sha((root/"locked.json").read_bytes()))
    save(root/"branch-report.json",report)
    print(fees,summary["main"],flush=True)
