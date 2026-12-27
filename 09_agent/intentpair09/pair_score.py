"""Only invoked after locking predictions. Read original pairs solely for grading."""
from collections import Counter,defaultdict
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal
from pair_inputs import check_inputs,check,sha,save,obj,read,b
from limit_calls import sol
from pair_flow import confirm,stamp
from grade_new import verdict
from fresh_pair import classes
from role_score import restored
from limit_score import grade as baseline,verify_report
from publish_limits import audit


def measure(rows,method):
    normal=[r for r in rows if not r["truth"]]
    faults=[r for r in rows if r["truth"]]
    def count(name):
        return sum(bool(r[method][name]) for r in rows)
    def hits(r):
        return set(r["truth"])&set(r[method]["sites"])
    def alert(r):
        return bool(r[method]["sites"])
    fp=sum(map(alert,normal))
    detected=sum(map(alert,faults))
    types=Counter(s.split(":")[0] for r in faults for s in r["truth"])
    actual=Counter(s.split(":")[0] for r in faults for s in hits(r))
    return dict(cases=len(rows),normal=len(normal),faults=len(faults),fp=fp,detected=detected,
        accurate=len(normal)-fp+detected,located=sum(actual.values()),locations=sum(types.values()),
        reported=sum(len(r[method]["sites"]) for r in rows),
        completeLocation=sum(len(hits(r))==len(r["truth"]) for r in faults),
        offered=count("offered"),correct=count("correct"),written=count("written"),
        falseReject=sum(r[method]["correct"] and not r[method]["written"] for r in faults),
        misrepair=count("written")-count("ok"),repaired=count("ok"),
        normalWrites=sum(r[method]["written"] for r in normal),
        types={k:[actual[k],v] for k,v in types.items()})


def metrics(rows):
    main=[r for r in rows if r["group"]=="main"]
    groups=dict(main=main,residual=[r for r in rows if r["group"]=="residual"],
                missing=[r for r in main if any(s.startswith("lost:") for s in r["truth"])],
                triple=[r for r in main if len(r["truth"])==3],
                templateFree=[r for r in main if r["templateFree"]])
    for flag in ("through","freeThrough","noPeer","nonRepeatThrough","commonFault"):
        groups[flag]=[r for r in main if r[flag]]
    for kind in sorted({r["kind"] for r in main}):
        groups["kind/"+kind]=[r for r in main if r["kind"]==kind]
    for board in sorted({r["board"] for r in main}):
        groups["board/"+board]=[r for r in main if r["board"]==board]
    return {name:{m:measure(g,m) for m in "ABC"} for name,g in groups.items()}


def report_case(root,r,gold,view,doc,labels):
    k=r["id"]
    folder=root/"loops"/k
    saved=obj(folder/"staged.json")
    a,plan=saved["A"],saved["B"]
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
    x=arm("A",a,"retained")
    y=arm("B",plan,"extended")
    z=arm("C",plan,"extended")
    cf=saved["audit"]
    check(z["written"]==bool(y["written"] and not cf["veto"]),"selective block")
    usage=dict(r["usage"])
    for arm_name,req in saved["requests"].items():
        usage["review"+arm_name]=obj(root/"loop-receipts"/(req["ticket"]+".json"))["usage"]
    return dict(id=k,board=r["board"],group=r["group"],kind=r["kind"],truth=truth,
        templateFree=r["templateFree"],noPeer=r["noPeer"],probe=r["rawProbe"],A=x,B=y,C=z,
        through=flags.get("through",False),freeThrough=flags.get("freeThrough",False),
        nonRepeatThrough=bool(flags.get("through") and r["noPeer"]),commonFault=bool(common),
        guards=cf["veto"] if cf else [],barriers=plan["barriers"],edits=plan["edits"],steps=plan["steps"],
        priorSteps=plan["priorSteps"],preserved=plan["reuse"],devices=plan["devices"],
        rechecked=plan.get("afterDevices",[]),reconstruction=plan["reconstruction"],
        joint=plan["joint"],slots=plan["slots"],cf=cf,preview=plan["preview"],previewOK=y["previewOK"],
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
    save(root/"pair-report.json",report)
    print(fees,summary["main"],flush=True)
