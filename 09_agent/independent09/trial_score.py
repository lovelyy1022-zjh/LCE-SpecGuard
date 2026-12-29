"""Grade immutable release decisions. No grading import is required for proposal generation."""
from collections import Counter,defaultdict
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal
from trial_inputs import check_inputs,check,sha,save,obj,read,b
from trial_flow import confirm,stamp,observations
from limit_calls import sol
from grade_new import verdict
from fresh_single import classes
from role_score import restored
from pair_score import metrics
from publish_sites import part
from publish_local import matches,inventory
from trial_run import PATHS
from joint_release import verified


def report_case(root,r,gold,view,doc,labels):
    k=r["id"]
    folder=root/"loops"/k
    result=obj(folder/"case.json")
    vote=obj(root/"loop-verdicts"/(k+".json"))
    truth=r["truth"]
    lost=next((s[5:] for s in truth if s.startswith("lost:")),None)
    common=[s[7:] for s in truth if s.startswith("common:")]
    flags=labels.get(lost,{})
    def arm(name):
        group=result[name]
        stage=group["plan"]
        source=folder/PATHS[name]
        outcome=verdict(source,gold,view,truth,stage["preview"])
        proposed=stage["proposal"]
        release=vote[name]["accepted"]
        claims=set(stage["claims"])
        if r["group"]=="residual":
            if name=="A":
                claims.update(result["probe"])
            else:
                claims=set(result["entry"]["alerts"])
        good=bool(proposed and outcome["ok"] and truth)
        if release:
            target=root/"loop-verdicts"/k/name
            check(proposed and vote[name]["reviewed"] and not vote[name]["reasons"] and
                  read(target)==read(source),"unaudited promotion")
            check(verdict(target,gold,view,truth,True)==outcome,"promotion drift")
        data=read(source) if stage["preview"] else None
        values=sum(restored(data,doc,ref) for ref in common) if data else 0
        return dict(sites=sorted(claims),offered=proposed,correct=good,written=release,
                    ok=bool(good and release),preview=stage["preview"],previewOK=outcome["ok"],
                    strict=outcome["strict"],commonPreview=values,commonWritten=values if release else 0,
                    gap=part(doc,b._parse(data),lost) if lost and data else None,
                    reviewed=vote[name]["reviewed"],reasons=vote[name]["reasons"])
    arms={n:arm(n) for n in "ABC"}
    entry=result["C"]
    partial=entry["local"]
    local_ok=False
    verified_sites=[]
    if partial:
        path=folder/"joint"/"local"
        data=read(path)
        check(verified(read(root/"inbox"/k),data,partial),"invalid partial")
        current=inventory(b._parse(data))
        original=inventory(doc)
        verified_sites=[s for s in partial if s in truth and matches(original,current,s)]
        local_ok=verdict(path,gold,view,truth,True)["ok"]
        if entry["rebuilt"]:
            check(data==read(folder/PATHS["C"]),"local promotion changed")
    if entry.get("channel"):
        path=folder/"channel"
        data=read(path)
        partial=entry["plan"]["edits"]
        check(verified(read(root/"inbox"/k),data,partial) and data==read(folder/"current"),"channel verification")
        current=inventory(b._parse(data))
        verified_sites=[s for s in partial if s in truth and matches(inventory(doc),current,s)]
        local_ok=verdict(path,gold,view,truth,True)["ok"]
    decoded=result["decoded"]
    conflicts=sorted("common:"+ref for ref,t in decoded.items() if t["discrepancy"])
    compatible=sorted(ref for ref in common if ref in decoded and
                      decoded[ref]["q"]==nominal(gold,ref))
    assembled=entry["originalOrder"]
    use=r["usage"]
    return dict(arms,id=k,board=r["board"],group=r["group"],kind=r["kind"],truth=truth,
        templateFree=bool(flags.get("templateFree")),noPeer=bool(flags.get("noPeer")),
        through=bool(flags.get("through")),freeThrough=bool(flags.get("freeThrough")),
        nonRepeatThrough=bool(flags.get("through") and flags.get("noPeer")),commonFault=bool(common),
        probe=result["probe"],shared=r["shared"],usage=use,bill=sol.cost(list(use.values()))["usd"],
        edits=entry["plan"]["edits"],local=partial,localOK=local_ok,localHits=verified_sites,
        rebuilt=bool(entry["rebuilt"] or entry.get("channel")),channel=bool(entry.get("channel")),advice=result["B"]["suggestions"],remainingAdvice=entry["suggestions"],
        steps=entry["plan"]["steps"],landing=entry["landing"],notes=vote["C"]["notes"],
        inputDevices=result["inputDevices"],scanned=result["entry"]["assessed"],
        decoded=sorted(decoded),disputes=conflicts,compatible=compatible,
        qualified=sorted(ref for ref,t in assembled.items() if t["discrepancy"] and t["clearance"]),
        unqualified={ref:t["hold"] for ref,t in assembled.items() if t["discrepancy"] and t["hold"]},
        residual=result["entry"]["alerts"],blocked=result["exit"]["alerts"],
        census=result["entry"]["passives"],inspected=result["exit"]["passives"],
        potential=result["entry"]["doubts"],countercheck=vote["C"]["audit"],
        geometric=result["extension"],previousLocal=result["A"]["local"],simulations=entry["simulations"])


def nominal(data,ref):
    from device_limits import value
    from trial_inputs import analyze
    return value(analyze(data)[1][ref])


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
        rules=stamp(root),source=inputs["pair"],revision="independent inventory before and after re-open",
        baseline="af2abc8 C",seal=sha((root/"locked.json").read_bytes()))
    save(root/"release-report.json",report)
    print(fees,summary["main"],flush=True)
