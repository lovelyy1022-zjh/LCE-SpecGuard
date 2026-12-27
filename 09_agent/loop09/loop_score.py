"""Only invoked after locking predictions. Read original pairs solely for grading."""
from collections import Counter,defaultdict
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal
from loop_inputs import check_inputs,check,sha,save,obj,read,b
from limit_calls import sol
from loop_flow import confirm,stamp
from grade_new import verdict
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
    for kind in sorted({r["kind"] for r in main}):
        groups["kind/"+kind]=[r for r in main if r["kind"]==kind]
    for board in sorted({r["board"] for r in main}):
        groups["board/"+board]=[r for r in main if r["board"]==board]
    return {name:{m:measure(g,m) for m in "ABC"} for name,g in groups.items()}


def report_case(root,r,gold,view):
    k=r["id"]
    folder=root/"loops"/k
    plan=obj(folder/"staged.json")
    gate=obj(root/"loop-verdicts"/(k+".json"))
    truth=r["truth"]
    check(gate["B"]==(r["final"]["written"] and not plan["guards"]),"B veto")
    def score(path,enabled):
        return verdict(path,gold,view,truth,enabled)
    preview=score(folder/"retained",plan["preview"])
    alternative=score(folder/"alternative",bool(plan["alternative"]))
    if plan["same"]:
        check(preview["ok"]==r["candidate"]["ok"],"copy score")
    def arm(sites,offered,ok,released,where=None):
        if released and where:
            path=root/"loop-verdicts"/k/where
            candidate=root/"revised"/k/"candidate" if where=="B" else folder/"retained"
            check(read(path)==read(candidate) and score(path,True)["ok"]==ok,"promoted bytes")
        check(not released or offered,"not a candidate")
        labels=set(sites)
        if r["group"]=="residual":
            labels.update(r["rawProbe"])
        good=bool(offered and ok and truth)
        return dict(sites=sorted(labels),offered=offered,correct=good,written=released,ok=good and released)
    a=arm(r["new"],r["candidate"]["written"],r["candidate"]["ok"],r["final"]["written"])
    bpath=arm(r["new"],r["candidate"]["written"],r["candidate"]["ok"],gate["B"],"B")
    c=arm(plan["claims"],plan["proposal"],preview["ok"],gate["C"],"C")
    usage=dict(r["usage"])
    if "request" in plan:
        usage["loop"]=obj(root/"loop-receipts"/(k+".json"))["usage"]
    check(not c["written"] or not plan["barriers"],"gate failure")
    return dict(id=k,board=r["board"],group=r["group"],kind=r["kind"],truth=truth,
        templateFree=r["templateFree"],noPeer=r["noPeer"],probe=r["rawProbe"],A=a,B=bpath,C=c,
        guards=plan["guards"],barriers=plan["barriers"],edits=plan["edits"],steps=plan["steps"],
        priorSteps=plan["priorSteps"],preserved=plan["same"],devices=plan["devices"],
        rechecked=plan.get("afterDevices",[]),reconstruction=plan["reconstruction"],
        alternative=plan["alternative"],alternativeOK=alternative["ok"],
        review=gate["review"],preview=plan["preview"],previewOK=preview["ok"],
        simulation=plan.get("simulation"),usage=usage,bill=sol.cost(list(usage.values()))["usd"])


def board(args):
    root,items,manifest=args
    origin=manifest["cases"][items[0]["id"]]["origin"]
    gold=b._seal_read(root/"truth"/"originals"/origin,manifest["originals"][origin])
    view=b._view(b._parse(gold))[0]
    check(all(manifest["cases"][r["id"]]["origin"]==origin for r in items),"mixed boards")
    return [report_case(root,r,gold,view) for r in items]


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
    for section in ("main","residual"):
        s=summary[section]["A"]
        t=base["summary"][section]["final"]
        check((s["written"],s["repaired"],s["misrepair"])==(t["writes"],t["ok"],t["bad"]),
              "prior scoring drift")
    fees=sol.cost([u for r in rows for u in r["usage"].values()])
    check(sum(Decimal(r["bill"]) for r in rows)==Decimal(fees["usd"]),"total")
    stages={k:sol.cost([r["usage"][k] for r in rows if k in r["usage"]])
            for k in sorted({k for r in rows for k in r["usage"]})}
    confirm(root)
    report=dict(model=base["model"],effort=base["effort"],rates=base["rates"],
        fees=fees,stages=stages,rows=rows,summary=summary,spice=base["summary"]["spice"],
        rules=stamp(root),source=inputs["loop"],audit=evidence,revision=base["revision"],
        baseline=base["seal"],seal=sha((root/"locked.json").read_bytes()))
    save(root/"loop-report.json",report)
    print(fees,summary["main"],flush=True)
