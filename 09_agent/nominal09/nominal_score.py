"""Compare sealed releases to the untouched pair only after the complete cohort has been locked."""
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
import sys
from nominal_inputs import HERE,check_inputs,check,sha,save,obj,read,b
from nominal_flow import confirm,stamp,observations
from grade_new import verdict
from fresh_single import classes
from role_score import restored
from publish_sites import part
from publish_local import matches,inventory
from nominal_run import PATHS
from joint_release import verified
from exclusive_vote import MODEL,DIGEST
sys.path.append(str(HERE.parent/"oneside09"))
from recount_bench import summary


def report_case(root,r,gold,view,doc,labels):
    k=r["id"]
    folder=root/"loops"/k
    case=obj(folder/"case.json")
    vote=obj(root/"loop-verdicts"/(k+".json"))
    truth=r["sites"]
    lost=next((s[5:] for s in truth if s.startswith("lost:")),None)
    common=[s[7:] for s in truth if s.startswith("common:")]
    flags=labels.get(lost,{})
    arms={}
    for name,path in PATHS.items():
        branch=case[name]
        stage=branch["plan"]
        source=folder/path
        outcome=verdict(source,gold,view,truth,stage["preview"])
        proposed=bool(stage["proposal"] and not stage["barriers"])
        release=vote[name]["accepted"]
        claims=set(stage["claims"])
        if r["group"]=="residual":
            claims=set(case["entry"]["alerts"])|{"common:"+x for x in case["orders"]}
            if name=="C":
                claims.update(case["pre"]["alarms"]+case["pre"]["watch"])
        good=bool(proposed and outcome["ok"] and truth)
        target=root/"loop-verdicts"/k/name
        check(release==target.exists() and proposed==vote[name]["reviewed"],"decision inventory")
        if release:
            check(proposed and not vote[name]["reasons"] and read(target)==read(source),"unaudited promotion")
            check(verdict(target,gold,view,truth,True)==outcome,"promotion drift")
        data=read(source) if stage["preview"] else None
        values=sum(restored(data,doc,ref) for ref in common) if data else 0
        arms[name]=dict(sites=sorted(claims),offered=proposed,correct=good,written=release,
                    ok=bool(good and release),preview=stage["preview"],previewOK=outcome["ok"],
                    strict=outcome["strict"],commonPreview=values,commonWritten=values if release else 0,
                    gap=part(doc,b._parse(data),lost) if lost and data else None,
                    reasons=vote[name]["reasons"],notes=vote[name]["notes"])
    partial=case["A"]["local"]
    verified_sites=[]
    if partial:
        path=folder/"joint"/"local"
        data=read(path)
        check(verified(read(root/"inbox"/k),data,partial),"invalid partial")
        current=inventory(b._parse(data))
        original=inventory(doc)
        verified_sites=[s for s in partial if s in truth and matches(original,current,s)]
    entry=case["C"]
    return dict(arms,id=k,board=r["board"],group=r["group"],kind=r["kind"],truth=truth,
        templateFree=bool(flags.get("templateFree")),noPeer=bool(flags.get("noPeer")),
        through=bool(flags.get("through")),freeThrough=bool(flags.get("freeThrough")),
        nonRepeatThrough=bool(flags.get("through") and flags.get("noPeer")),commonFault=bool(common),
        edits=entry["plan"]["edits"],local=partial,localHits=verified_sites,
        nominals={r:x["state"] for r,x in case["pre"]["rows"].items()},untouched=vote["C"]["unchanged"],
        purchase=entry.get("purchase"),orders=sorted(case["orders"]),reviews=case["mapping"],
        extraGeometry=bool(case["extension"]["materialized"]),scanned=case["entry"]["passives"],
        assessed=case["entry"]["assessed"],simulations=entry["simulations"])


def board(args):
    root,items,manifest=args
    origin=items[0]["origin"]
    gold=b._seal_read(root/"truth"/"originals"/origin,manifest["originals"][origin])
    doc=b._parse(gold)
    labels=classes(doc)
    view=b._view(doc)[0]
    check(all(r["origin"]==origin for r in items),"mixed boards")
    return [report_case(root,r,gold,view,doc,labels) for r in items]


def grade(root):
    confirm(root)
    inputs=check_inputs(root)
    jobs,votes=observations(root)
    raw=(root/"truth"/"manifest.json").read_bytes()
    check(sha(raw)==inputs["seal"],"injection seal")
    manifest=obj(root/"truth"/"manifest.json")
    groups=defaultdict(list)
    check(set(manifest["cases"])==set(jobs),"case inventory")
    for k,case in manifest["cases"].items():
        groups[case["board"]].append(dict(case,id=k))
    with ProcessPoolExecutor(max_workers=4) as workers:
        rows=sum(workers.map(board,[(root,g,manifest) for g in groups.values()]),[])
    rows.sort(key=lambda r:r["id"])
    stats=summary(rows)
    confirm(root)
    report=dict(model=MODEL,digest=DIGEST,apiCalls=0,rows=rows,summary=stats,votes=votes,
        rules=stamp(root),source=inputs["pair"],seal=sha((root/"locked.json").read_bytes()))
    save(root/"release-report.json",report)
    print(stats["main"],flush=True)
