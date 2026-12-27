"""Only invoked after locking predictions. Read original pairs solely for grading."""
from collections import Counter,defaultdict
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal
from single_inputs import check_inputs,check,sha,save,obj,read,b
from limit_calls import sol
from single_flow import confirm,stamp
from grade_new import verdict
from fresh_single import classes
from role_score import restored
from single_flow import observations


from pair_score import measure,metrics


def report_case(root,r,gold,view,doc,labels):
    k=r["id"]
    folder=root/"loops"/k
    prior=obj(folder/"branch.json")["plan"]
    branch=obj(folder/"single.json")
    plan=branch["plan"]
    gate=obj(root/"loop-verdicts"/(k+".json"))
    truth=r["truth"]
    lost=next((s[5:] for s in truth if s.startswith("lost:")),None)
    common=[s[7:] for s in truth if s.startswith("common:")]
    flags=labels.get(lost,{})
    r["rawProbe"]=branch["rawProbe"]
    r["templateFree"]=bool(flags.get("templateFree"))
    r["noPeer"]=bool(flags.get("noPeer"))
    def arm(name,stage,path):
        source=folder/path
        candidate=verdict(source,gold,view,truth,stage["preview"])
        offered=stage["proposal"]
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
    x=arm("A",prior,"examined")
    y=arm("B",dict(prior,claims=branch["claims"]),"examined")
    z=arm("C",plan,"selected")
    same=bool(y["preview"] and z["preview"] and read(folder/"examined")==read(folder/"selected"))
    check(same==branch["sameCandidate"],"same-candidate drift")
    check(y["written"]==bool(x["written"] and not branch["guards"]),"residual veto")
    usage=r["usage"]
    shared=r["shared"]
    cf=branch["audit"]
    partial=branch["local"]
    localOK=False
    if partial:
        from selective import verified
        data=read(root/"inbox"/k)
        check(verified(data,read(folder/"local"),partial),"partial verification")
        localOK=verdict(folder/"local",gold,view,truth,True)["ok"]
    return dict(local=partial,localOK=localOK,landing=branch["landing"],inputDevices=branch["inputDevices"],
        simulations=branch["simulations"],id=k,board=r["board"],group=r["group"],kind=r["kind"],truth=truth,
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
    inputs=check_inputs(root)
    mask,review=(observations(root,p) for p in ("mask","review"))
    raw=(root/"truth"/"manifest.json").read_bytes()
    check(sha(raw)==inputs["seal"],"injection seal")
    manifest=obj(root/"truth"/"manifest.json")
    groups=defaultdict(list)
    check(set(manifest["cases"])==set(mask)==set(review),"case inventory")
    for k,case in manifest["cases"].items():
        receipts={**mask[k],**review[k]}
        usage={n:t["usage"] for n,t in receipts.items() if t["owner"]==k}
        shared={n:t["owner"] for n,t in receipts.items() if t["owner"]!=k}
        groups[case["board"]].append(dict(case,id=k,truth=case["sites"],usage=usage,shared=shared))
    with ProcessPoolExecutor(max_workers=5) as workers:
        rows=sum(workers.map(board,[(root,g,manifest) for g in groups.values()]),[])
    rows.sort(key=lambda r:r["id"])
    summary=metrics(rows)
    fees=sol.cost([u for r in rows for u in r["usage"].values()])
    check(sum(Decimal(r["bill"]) for r in rows)==Decimal(fees["usd"]),"total")
    stages={k:sol.cost([r["usage"][k] for r in rows if k in r["usage"]])
            for k in sorted({k for r in rows for k in r["usage"]})}
    confirm(root)
    report=dict(model=sol.MODEL,effort=sol.EFFORT,rates=sol.RATES,
        fees=fees,stages=stages,rows=rows,summary=summary,
        spice=dict(additionalGroups=sum(x["simulations"] for x in rows)),
        rules=stamp(root),source=inputs["pair"],revision="masked and independent review",
        baseline="00549b9 shared front end",seal=sha((root/"locked.json").read_bytes()))
    save(root/"single-report.json",report)
    print(fees,summary["main"],flush=True)
