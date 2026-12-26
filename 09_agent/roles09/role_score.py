"""Unlock clean pairs only after both decision sets are sealed. No outbound API."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from decimal import Decimal
from collections import Counter
import json
from role_calls import obj, check, sol
from role_inputs import classes, read, b, save, sha
from grade_new import metrics, verdict, classification
from geo_rebuild import anchors, quantity, signature


def repair(rows,k):
    writes=[r[k] for r in rows if r[k]["written"]]
    return dict(writes=len(writes),ok=sum(bool(r["truth"]) and r[k]["ok"] for r in rows),
                bad=sum(not v["ok"] for v in writes),strict=sum(bool(r["truth"]) and r[k]["strict"] for r in rows),
                normalWrites=sum(not r["truth"] and r[k]["written"] for r in rows))


def scores(rows):
    return {**{k:metrics(rows,k) for k in ("old","new","probe","recheck")},
            **{k:repair(rows,k) for k in ("control","candidate","final")}}


def totals(rows):
    main=[r for r in rows if r["group"]=="main"]
    residual=[r for r in rows if r["group"]=="residual"]
    lost=[r for r in main if r["missing"]]
    shared=[r for r in main if r["common"]]
    trials=[t for r in rows for t in r["trials"]]
    conditions=[c for t in trials for c in t["conditions"]]+[c for r in rows for c in r["sweep"]]
    stages=sorted({s for r in rows for s in r["usage"]})+["total"]
    costs={s:sol.cost([v for r in rows for k,v in r["usage"].items() if s in (k,"total")]) for s in stages}
    return dict(main=scores(main),residual=scores(residual),missing=scores(lost),
        unique=scores([r for r in lost if r["unique"]]),
        genericUnique=scores([r for r in lost if r["unique"] and not r["fixed"]]),
        isolated=scores([r for r in lost if r["unique"] and r["isolated"] and not r["fixed"]]),
        strictPeer=scores([r for r in lost if r["strictPeer"]]),
        noClass=scores([r for r in lost if r["noClass"]]),
        noPeer=scores([r for r in lost if r["noPeer"]]),
        triple=scores([r for r in main if len(r["truth"])==3]),common=scores(shared),multi=scores([r for r in main if len(r["truth"])>1]),
        byKind={k:scores([r for r in main if r["kind"]==k]) for k in sorted({r["kind"] for r in main})},
        byBoard={k:scores([r for r in main if r["board"]==k]) for k in sorted({r["board"] for r in main})},
        nominalRestored={k:sum(r[k].get("restored",False) for r in shared) for k in ("control","final")},
        spice=dict(groups=len(trials),grounded=sum(bool(t["conditions"]) for t in trials),
                   batches=len(conditions),complete=sum(t["complete"] for t in conditions),
                   runs=sum(t["runs"] for t in conditions),cache=sum(t["cacheHits"] for t in conditions),
                   modes=dict(Counter(t["condition"]["mode"] for t in conditions))),costs=costs)


def verify_report(report):
    rows=report["rows"]
    check(len(rows)==len({r["id"] for r in rows})==288,"records")
    check(len({r["board"] for r in rows})==12,"boards")
    for board in {r["board"] for r in rows}:
        check(Counter(r["group"] for r in rows if r["board"]==board)=={"main":20,"residual":4},"split")
    check(totals(rows)==report["summary"],"derived totals")
    for r in rows:
        check(sol.cost(list(r["usage"].values()))["usd"]==r["bill"],"cost")
        stages={"first","probe"}
        if r["priorCandidate"]:
            stages.add("audit")
        if r["options"]:
            stages.add("options")
        if r["masked"]:
            stages.add("masked")
        if r["candidate"]["written"] and not r["shared"]:
            stages.add("post")
        check(stages==set(r["usage"]),"missing receipt")
        for marker in ("noPeer","strictPeer","noClass","noPackage"):
            check(isinstance(r[marker],bool),"subgroup")
        check(r["noPeer"]==(r["unique"] and r["isolated"] and not r["fixed"]),"noPeer mismatch")
        check(r["strictPeer"]==(r["noPeer"] and r["noPackage"]),"strict group drift")
        if r["final"]["written"]:
            check(not r["pending"] and r["checks"] and all(v["ok"] for v in r["checks"]),"unsafe promotion")
            check(r["candidate"]==r["final"] and r["attested"] and not r["blocked"],"release")
        if r["shared"]:
            check(r["priorCandidate"] and r["candidate"]["written"],"sharing mismatch")
    check(sum(Decimal(r["bill"]) for r in rows)==Decimal(report["summary"]["costs"]["total"]["usd"]),"invoice")


def restored(pair,doc,ref):
    recovered=b._parse(pair)
    for ext,path in (("sch",".//parts/part"),("brd",".//elements/element")):
        def value(d):
            matches=[p for p in d[ext].findall(path) if p.get("name")==ref]
            return quantity(matches[0].get("value"),ref[0]) if len(matches)==1 else None
        if value(doc) is None or value(doc)!=value(recovered):
            return False
    return True


def grade_board(root,origin,files,cases):
    gold=b._seal_read(root/"truth"/"originals"/origin,files)
    doc=b._parse(gold)
    strict=b._view(doc)[0]
    ps,_,_,_,_,pins=anchors.connectivity(anchors.electrical_data(doc))
    def family(r):
        return (r[0],tuple(signature(pins[r].values())),ps[r].get("deviceset"))
    families=Counter(family(r) for r in pins if r.startswith(("R","C")) and r in ps)
    labels=classes(doc)
    rows=[]
    for key,item in cases.items():
        if item["origin"]!=origin:
            continue
        b._seal_read(root/"inbox"/key,item["files"])
        sites=sorted(item["sites"])
        old=obj(root/"working"/key/"staged.json")
        new=obj(root/"revised"/key/"staged.json")
        plan=new["new"]
        decision=obj(root/"decisions"/(key+".json"))
        v=decision["decisions"]
        common=next((s.split(":")[1] for s in sites if s.startswith("common:")),None)
        lost=next((s.split(":")[1] for s in sites if s.startswith("lost:")),None)
        def score(path,written):
            out=verdict(path,gold,strict,sites,written)
            if common and written:
                out["restored"]=restored(read(path),doc,common)
            return out
        a,bpath=root/"decisions"/key/"old",root/"decisions"/key/"new"
        control=score(a,v["old"]["accepted"])
        final=score(bpath,v["new"]["accepted"])
        if final["written"]:
            check(read(bpath)==read(root/"revised"/key/"candidate"),"unverified promotion")
        candidate=final if final["written"] else score(root/"revised"/key/"candidate",plan["candidate"])
        usage={s:obj(root/(s+"-receipts")/(key+".json"))["usage"]
               for s in ("first",*old["requests"],*new["requests"])}
        probe=decision["reviews"]["probe"]["sites"]
        # Fresh, context-free review of the residual input, including local cross-checks.
        recheck=sorted(set(probe)|set(plan["sites"]))
        rows.append(dict(id=key,board=item["board"],kind=item["kind"],group=item["group"],
            truth=sites,old=new["old"]["sites"],new=plan["sites"],probe=sorted(set(probe)|set(new["old"]["sites"])),recheck=recheck,rawProbe=probe,
            control=control,final=final,candidate=candidate,priorCandidate=new["old"]["candidate"],
            shared=new["shared"],masked="masked" in old["requests"],options="options" in old["requests"],common=bool(common),
            noPeer=bool(lost and labels[lost]["noPeer"]),strictPeer=bool(lost and labels[lost]["strictPeer"]),
            noClass=bool(lost and labels[lost]["noClass"]),noPackage=bool(lost and labels[lost]["noPackage"]),
            checks=plan["checks"],pending=plan["pending"],preview=plan["preview"],
            oldGrounded=sum(bool(t["conditions"]) for t in new["old"]["trials"]),
            oldTrials=len(new["old"]["trials"]),roles=plan["roles"],
            isolated=bool(lost and families[family(lost)]==1),**classification(doc,sites),
            reason=v["new"]["reason"],trials=plan["trials"],sweep=plan.get("operating",[]),attested=plan.get("attest",{}).get("ok",False),
            blocked=decision["reviews"].get(v["new"]["review"],{}).get("stop",False),
            usage=usage,bill=sol.cost(list(usage.values()))["usd"]))
    return rows


def grade(root):
    from role_driver import verify, final_snapshot, checklock, repair_lock
    keys=verify(root)
    repair=repair_lock(root)
    check(obj(root/"sealed.json")==final_snapshot(root),"decision drift")
    for phase in (False,True):
        checklock(root,phase)
    data=(root/"truth"/"manifest.json").read_bytes()
    check(sha(data)==obj(root/"freeze.json")["seal"],"labels")
    manifest=json.loads(data)
    check(set(manifest["cases"])==set(keys),"inventory")
    rows=[]
    with ProcessPoolExecutor(max_workers=5) as pool:
        tasks=[pool.submit(grade_board,root,k,v,manifest["cases"]) for k,v in manifest["originals"].items()]
        for t in tasks:
            rows.extend(t.result())
    rows.sort(key=lambda r:r["id"])
    check(obj(root/"sealed.json")==final_snapshot(root),"changed during grading")
    report=dict(repair=repair,model=sol.MODEL,effort=sol.EFFORT,rates=sol.RATES,revision=obj(root/"revision.json"),
        seal=sha((root/"sealed.json").read_bytes()),rows=rows,summary=totals(rows))
    verify_report(report)
    from scorecard import summarize
    cross=summarize(rows)
    for k in ("main","triple","missing","unique","common","residual"):
        for stage in ("control","final"):
            for metric in ("writes","ok","bad","normalWrites"):
                check(cross[k][stage][metric]==report["summary"][k][stage][metric],"independent grading")
    save(root/"results.json",report)
    print(report["summary"]["costs"],flush=True)


if __name__=="__main__":
    import sys
    data=obj(Path(sys.argv[1]))
    verify_report(data)
    print("verified",data["summary"]["costs"]["total"])
