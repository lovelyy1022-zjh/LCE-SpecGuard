"""Independent read-only grading. Open truth only after both rounds are sealed."""
from collections import Counter
from decimal import Decimal
import json
from pathlib import Path

from first import obj, check, jobs, sol
from prepare_new import b,read,sha,save
from reblind09.equivalence import assess
from geo_rebuild import nominal,anchors


def metrics(rows,key):
    faults=[r for r in rows if r["truth"]]
    return dict(n=len(rows),faults=len(faults),normal=len(rows)-len(faults),
        correct=sum(bool(r[key])==bool(r["truth"]) for r in rows),
        detected=sum(bool(r[key]) for r in faults),
        fp=sum(bool(r[key]) and not r["truth"] for r in rows),
        located=sum(len(set(r[key])&set(r["truth"])) for r in rows),
        total=sum(len(r["truth"]) for r in rows),
        reported=sum(len(set(r[key])) for r in rows),
        exact=sum(set(r[key])==set(r["truth"]) for r in faults))


def summarize(rows):
    result={k:metrics(rows,k) for k in ("old","sites","second")}
    for stage in ("base","candidate","final"):
        written=[r for r in rows if r[stage]["written"]]
        result[stage]=dict(writes=len(written),normalWrites=sum(not r["truth"] for r in written),
            correct=sum(bool(r["truth"]) and r[stage]["ok"] for r in written),
            failed=sum(not r[stage]["ok"] for r in written),
            strict=sum(r[stage]["strict"] and bool(r["truth"]) for r in written))
    return result


def totals(rows):
    main=[r for r in rows if r["group"]=="main"]
    residual=[r for r in rows if r["group"]=="residual"]
    missing=[r for r in main if r["missing"]]
    attempts=[r for r in main if r["candidate"]["written"]]
    wrong=[r for r in attempts if not r["candidate"]["ok"]]
    right=[r for r in attempts if r["candidate"]["ok"]]
    return dict(main=summarize(main),residual=summarize(residual),missing=summarize(missing),
        multi=summarize([r for r in main if len(r["truth"])>1]),
        unique=summarize([r for r in missing if r["unique"]]),
        genericUnique=summarize([r for r in missing if r["unique"] and not r["fixed"]]),
        byKind={k:summarize([r for r in main if r["kind"]==k]) for k in sorted({r["kind"] for r in main})},
        byBoard={k:summarize([r for r in main if r["board"]==k]) for k in sorted({r["board"] for r in main})},
        audit=dict(bad=len(wrong),good=len(right),badVeto=sum(r["veto"] for r in wrong),
            goodVeto=sum(r["veto"] for r in right),badBlocked=sum(not r["final"]["written"] for r in wrong),
            goodBlocked=sum(not r["final"]["written"] for r in right)),
        costs={k:sol.cost([u for r in rows for stage,u in r["usage"].items() if stage==k or k=="total"])
               for k in ("first","probe","audit","total")})


def classification(doc,sites):
    name=next((s[5:] for s in sites if s.startswith("lost:")),None)
    if not name:
        return dict(missing=False,unique=False,fixed=False)
    ps,el,n,wanted,actual,pins=anchors.connectivity(anchors.electrical_data(doc))
    kind=name[0]
    unique=sum(sorted(p.values())==sorted(pins[name].values()) for r,p in pins.items()
               if r.startswith(kind))==1
    return dict(missing=True,unique=unique,fixed=bool(nominal(kind,ps[name].get("deviceset",""))))


def verdict(path,gold,strict,sites,written):
    if not written:
        return dict(written=False,ok=False,strict=False)
    data=read(path)
    eq=assess(gold,data,sites)
    return dict(written=True,ok=eq["equivalent"],unknown=eq["unknown"],note=eq["reason"],
                strict=b._view(b._parse(data))[0]==strict)


def grade(root):
    from run_pair import snapshots,stamp
    check(obj(root/"predictions.json")==snapshots(root,["decisions","audit-receipts","probe-receipts"]),"decision drift")
    check(obj(root/"staged_index.json")==snapshots(root,["first-receipts","working"]),"stage drift")
    check(obj(root/"revision.json")==dict(code=stamp(),first=sha((root/"freeze.json").read_bytes())),"code drift")
    requests=jobs(root)
    truth=root/"truth"
    check(sha((truth/"manifest.json").read_bytes())==obj(root/"freeze.json")["seal"],"label drift")
    manifest=obj(truth/"manifest.json")
    check(set(requests)==set(manifest["cases"]),"case inventory")
    rows=[]
    reasons={"independent veto":"独立复检未通过","range conflict":"改动后超出原推断区间",
        "no supported repair":"没有证据充分的修复项","passed":"已核对副本并放行",
        "incomplete initial answer":"初判信息不足","edited branch unresolved":"改动支路未通过验算"}
    for origin,files in manifest["originals"].items():
        gold=b._seal_read(truth/"originals"/origin,files)
        doc=b._parse(gold)
        strict=b._view(doc)[0]
        for key,item in manifest["cases"].items():
            if item["origin"]!=origin:
                continue
            folder=root/"working"/key
            sites=sorted(item["sites"])
            base=obj(folder/"base"/"prediction.json")
            new=obj(folder/"staged.json")["proposal"]
            decision=obj(root/"decisions"/(key+".json"))
            b._seal_read(root/"inbox"/key,item["files"])
            usage={}
            for stage in ["first",*decision["reviews"]]:
                row=obj(root/(stage+"-receipts")/(key+".json"))
                usage[stage]=row["usage"]
            control=verdict(folder/"base",gold,strict,sites,base["written"])
            candidate=verdict(folder/"candidate",gold,strict,sites,new["candidate"])
            final=verdict(root/"decisions"/key,gold,strict,sites,decision["accepted"])
            check(not final["written"] or candidate==final,"release drift")
            audit=decision["reviews"].get("audit",{})
            rows.append(dict(id=key,board=item["board"],group=item["group"],kind=item["kind"],
                truth=sites,old=base["sites"],sites=new["sites"],raw=base["raw"],
                second=decision["reviews"]["probe"]["sites"],after=audit.get("sites",[]),
                veto=audit.get("stop",False),base=control,candidate=candidate,final=final,
                slot=new["slot"],rebuilt=new["rebuilt"],**classification(doc,sites),
                reason=reasons.get(decision["reason"],decision["reason"]),
                bill=sol.cost(list(usage.values()))["usd"],usage=usage))
    results=dict(plan=sha((root/"freeze.json").read_bytes()),revision=obj(root/"revision.json"),
        predictions=sha((root/"predictions.json").read_bytes()),staged=sha((root/"staged_index.json").read_bytes()),
        model=sol.MODEL,effort=sol.EFFORT,rates=sol.RATES,rows=rows,summary=totals(rows))
    verify(results)
    save(root/"results.json",results)
    print(json.dumps({k:v for k,v in results["summary"].items() if k in ("main","missing","audit","costs")}))


def verify(results):
    rows=results["rows"]
    check(len(rows)==len(set(r["id"] for r in rows)),"row count")
    check(results["summary"]==totals(rows),"summary mismatch")
    for r in rows:
        check(set(r["usage"])==({"first","probe","audit"} if r["candidate"]["written"] else
              {"first","probe"}),"missing review")
        check(sol.cost(list(r["usage"].values()))["usd"]==r["bill"],"receipt mismatch")
        check(not (r["final"]["written"] and (r["veto"] or r["candidate"]!=r["final"])),"gate mismatch")
    check(sum(Decimal(r["bill"]) for r in rows)==Decimal(results["summary"]["costs"]["total"]["usd"]),"bill")
