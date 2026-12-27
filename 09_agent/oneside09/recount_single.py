"""Recompute published oneside09 scores and billing with the standard library.

Checks internal consistency of the case ledger. Physical equivalence and source
provenance require the separate sealed-file grader. Counts refer to cases except
for explicit branch counters and de-duplicated (board, lost reference) sites.
"""
import argparse
from collections import Counter, defaultdict
from decimal import Decimal
import json
from math import isfinite
from pathlib import Path

ARMS = "ABC"
FLAGS = ("templateFree", "through", "freeThrough", "noPeer", "nonRepeatThrough", "commonFault")
FIELDS = ("prompt", "completion", "reasoning", "cached", "write")
NORMAL = {"clean", "notation", "order"}
PLAN = {
    "main": Counter({"clean":1,"notation":1,"order":1,"lost":4,"value":1,"common":2,
                     "open":1,"open-open":1,"common-value":1,"common-open":1,"lost-open":1,
                     "lost-value":1,"lost-value-open":2,"lost-common-open":2}),
    "residual": Counter({"clean":1,"lost":1,"open":1,"common":1})
}


def require(test, message):
    if not test:
        raise ValueError(message)


def strings(values, key):
    require(isinstance(values, list) and all(isinstance(s,str) and s for s in values)
            and len(values)==len(set(values)), key)


def count(v):
    return type(v) is int and v>=0


def validate_rows(rows):
    require(len(rows)==288 and len({r["id"] for r in rows})==288, "case inventory")
    boards = defaultdict(lambda: defaultdict(Counter))
    single, triple = Counter(), Counter()
    labels = {}
    for r in rows:
        board, group, kind = (r[k] for k in ("board","group","kind"))
        require(group in PLAN and kind in PLAN[group], "cohort or injection kind")
        boards[board][group][kind]+=1
        strings(r["truth"],"truth sites")
        types = []
        lost = None
        for site in r["truth"]:
            fault, sep, loc = site.partition(":")
            ref, dot, pad = loc.partition(".")
            require(sep and ref and (bool(dot)==(fault=="open")) and (not dot or pad),
                    "malformed fault")
            types.append(fault)
            if fault=="lost":
                lost = (board,ref)
        require(sorted(types)==([] if kind in NORMAL else sorted(kind.split("-"))),"truth vs kind")
        require(all(type(r[k]) is bool for k in FLAGS),"strata flags")
        require(r["freeThrough"]==(r["through"] and r["templateFree"])
                and r["nonRepeatThrough"]==(r["through"] and r["noPeer"])
                and r["commonFault"]==("common" in types),"strata intersections")
        if lost:
            mask=tuple(r[k] for k in FLAGS if k!="commonFault")
            require(labels.setdefault(lost,mask)==mask,"inconsistent site classification")
            if group=="main":
                if kind=="lost":
                    single[lost]+=1
                if len(types)==3:
                    triple[lost]+=1
        else:
            require(not any(r[k] for k in FLAGS if k!="commonFault"),"class without missing component")
        validate_arms(r, types.count("common"))
    require(len(boards)==12 and all(dict(b)==PLAN for b in boards.values()),"per-board plan")
    require(single==triple and len(single)==48,"single vs triple missing sites")


def validate_arms(row, n_common):
    truth=bool(row["truth"])
    for k in ARMS:
        arm=row[k]
        strings(arm["sites"],"duplicate claims")
        require(all(type(arm[v]) is bool for v in
                    ("preview","previewOK","strict","offered","correct","written","ok")),"decision type")
        require(arm["preview"] or not (arm["previewOK"] or arm["strict"] or arm["offered"]),
                "unavailable preview")
        require(arm["correct"]==(truth and arm["offered"] and arm["previewOK"]),
                "correct candidate")
        require(not arm["written"] or arm["offered"],"unoffered promotion")
        require(arm["ok"]==(arm["correct"] and arm["written"]),"whole case success")
        n=arm["commonPreview"]
        require(count(n) and n<=n_common and (not n or arm["preview"])
                and count(arm["commonWritten"]) and arm["commonWritten"]==(n if arm["written"] else 0),
                "common-value branch")
        if row["group"]=="residual":
            require(set(row["probe"])<=set(arm["sites"]),"missing independent probe")
    a,b,c=(row[k] for k in ARMS)
    mutable={"sites","written","ok","commonWritten"}
    require({k:v for k,v in a.items() if k not in mutable}
            =={k:v for k,v in b.items() if k not in mutable},"B changed candidate")
    require(b["written"]==(a["written"] and not row["guards"]),"residual veto")
    require(row["preview"] is c["preview"] and row["previewOK"] is c["previewOK"],
            "C preview alias")
    require(not c["written"] or not row["barriers"],"blocked C release")
    require(isinstance(row["arbitration"],list),"arbitration inventory")
    for note in row["arbitration"]:
        require(isinstance(note["site"],str) and isinstance(note["reason"],str)
                and type(note["cleared"]) is bool,"arbitration record")
        require(not c["written"] or note["cleared"],"unresolved objection")
    same=row["sameCandidate"]
    require(type(same) is bool and row.get("preserved",same)==same,"preserved preview")
    if same:
        require(b["preview"] and c["preview"] and all(
                b[k]==c[k] for k in ("previewOK","strict","commonPreview")),"same-copy verdict")
    validate_scan(row["scan"])
    active=[x for x in row["scan"]["alerts"] if x["block"]]
    require(row["guards"]==sorted({x["reason"] for x in active}),"guard vs scan")
    sites={x["site"] or "unlocated:vacancy" for x in active}
    require(set(b["sites"])==set(a["sites"])|sites,"B claim inventory")
    if row.get("finalScan") is not None:
        validate_scan(row["finalScan"])
    cf=row["cf"]
    require((cf is not None)==c["preview"],"missing counterfactual")
    if cf is not None:
        validate_cf(cf)
        if c["written"]:
            cleared={x["reason"] for x in row["arbitration"] if x["site"]=="network" and x["cleared"]}
            require(set(cf["veto"])<=cleared,"unreviewed counterfactual objection")


def validate_scan(scan):
    require(count(scan["scanned"]) and isinstance(scan["alerts"],list),"branch scan")
    for alert in scan["alerts"]:
        require(isinstance(alert["site"],str) and isinstance(alert["reason"],str)
                and type(alert["block"]) is bool,"scan alert")


def validate_cf(cf):
    require(all(count(cf[k]) for k in ("passives","usable","skipped","measured","scenarios","weak")),
            "counterfactual totals")
    require(cf["passives"]==cf["usable"]+cf["skipped"] and cf["weak"]<=cf["measured"]<=cf["usable"]
            and cf["scenarios"]==6*cf["measured"],"counterfactual coverage")
    for key in ("inferred","balanced","veto"):
        strings(cf[key],"counterfactual list")
    require(len(set(cf["inferred"]) | set(cf["balanced"]))<=cf["usable"],"counterfactual inventory")
    if "response" in cf:
        require(isinstance(cf["response"],dict) and len(cf["response"])==cf["measured"],
                "response inventory")
        for pair in cf["response"].values():
            require(len(pair)==2 and all(len(v)==4 and all(type(x) in (int,float) and isfinite(x)
                    and x>=0 for x in v) and v[0]>0 for v in pair),"counterfactual response")


def outcomes(rows, arm):
    keys = ("cases normal faults accurate detected fp locations reported located completeLocation "
            "offered correct written repaired falseReject misrepair normalWrites").split()
    c=Counter(dict.fromkeys(keys,0))
    branches=defaultdict(lambda:[0,0])
    for row in rows:
        v=row[arm]
        truth,claims=set(row["truth"]),set(v["sites"])
        fault,alert=bool(truth),bool(claims)
        c.update(cases=1,normal=not fault,faults=fault,accurate=fault==alert,detected=fault and alert,
                 fp=alert and not fault,locations=len(truth),reported=len(claims),located=len(truth&claims),
                 completeLocation=fault and truth<=claims,offered=v["offered"],correct=v["correct"],
                 written=v["written"],repaired=v["ok"],falseReject=v["correct"] and not v["written"],
                 misrepair=v["written"] and not v["ok"],normalWrites=not fault and v["written"])
        for label in truth:
            numbers=branches[label.partition(":")[0]]
            numbers[0]+=int(label in claims)
            numbers[1]+=1
    return dict(c,types=dict(branches))


def billing(report):
    rates={k:Decimal(str(v)) for k,v in report["rates"].items()}
    require(rates=={"input":Decimal(2),"cached":Decimal(".10"),"write30m":Decimal("2.50"),
                    "output":Decimal(10)},"protocol rates")
    totals=Counter()
    stages=defaultdict(Counter)

    def dollars(u):
        plain=u["prompt"]-u["cached"]-u["write"]
        return (rates["input"]*plain+rates["cached"]*u["cached"]+rates["write30m"]*u["write"]
                +rates["output"]*u["completion"])/1000000

    def reconcile(u, reported):
        require(all(count(reported[k]) and u[k]==reported[k] for k in (*FIELDS,"calls"))
                and dollars(u)==Decimal(str(reported["usd"])),"receipt totals")

    owners={r["id"]:r["usage"] for r in report["rows"]}
    for row in report["rows"]:
        require("mask00" in row["usage"] or "mask00" in row["shared"],"missing mask")
        require(isinstance(row["shared"],dict),"shared receipt map")
        for stage,owner in row["shared"].items():
            require(owner in owners and stage not in row["usage"] and stage in owners[owner],
                    "shared receipt ownership")
        charge=Decimal(0)
        for name,u in row["usage"].items():
            require(all(count(u[x]) for x in FIELDS) and 0<u["prompt"]<=272000
                    and u["cached"]+u["write"]<=u["prompt"]
                    and u["reasoning"]<=u["completion"]<=3072,"billing counters")
            for counter in (totals,stages[name]):
                counter["calls"]+=1
                for field in FIELDS:
                    counter[field]+=u[field]
            charge+=dollars(u)
        require(charge==Decimal(str(row["bill"])),"case bill")
    require(stages.keys()==report["stages"].keys(),"stage inventory")
    reconcile(totals,report["fees"])
    for name,u in stages.items():
        reconcile(u,report["stages"][name])
    return dict(totals,usd=format(dollars(totals),".8f"))


def compare(rows, left, right):
    transitions=Counter()
    for row in rows:
        a,b=row[left],row[right]
        if a["written"] and b["written"]:
            if a["ok"]!=b["ok"]:
                transitions["corrected" if b["ok"] else "degraded"]+=1
        elif a["written"]:
            transitions["lostCorrect" if a["ok"] else "stoppedWrong"]+=1
        elif b["written"]:
            transitions["extraCorrect" if b["ok"] else "extraWrong"]+=1
    return dict(transitions)


def split(rows):
    main=[r for r in rows if r["group"]=="main"]
    groups={"main":main,"residual":[r for r in rows if r["group"]=="residual"],
            "triple":[r for r in main if len(r["truth"])==3],
            "missing":[r for r in main if r["kind"].startswith("lost")]}
    groups.update({k:[r for r in main if r[k]] for k in FLAGS})
    for row in main:
        for field in ("kind","board"):
            groups.setdefault(field+"/"+row[field],[]).append(row)
    return groups


def sites(rows):
    return {(row["board"],s) for row in rows for s in row["truth"] if s.startswith("lost:")}


def preview(rows,arm):
    chosen=[r for r in rows if r["truth"] and r[arm]["preview"]]
    good=[r for r in chosen if r[arm]["previewOK"]]
    released=[r for r in good if r[arm]["ok"]]
    return dict(previews=len(chosen),previewOK=len(good),previewLoss=len(good)-len(released),
                previewNotOffered=sum(not r[arm]["offered"] for r in good),
                commonPreview=sum(r[arm]["commonPreview"] for r in rows),
                commonWritten=sum(r[arm]["commonWritten"] for r in rows),
                sitesPreviewOK=len(sites(good)),sitesRecovered=len(sites(released)))


def paired(batch):
    """Case-paired wins and losses, from A to C. Missed and extra alarms remain distinct."""
    def state(r, k):
        v=r[k]
        truth=set(r["truth"])
        claims=set(v["sites"])
        result={"accuracy":bool(truth)==bool(claims)}
        if truth:
            result.update(anyAlarm=bool(claims),allLocated=truth<=claims,wholeCase=v["ok"])
        else:
            result["quiet"]=not claims
        return result

    table=defaultdict(lambda:dict(neither=0,both=0,gained=0,lost=0))
    for row in batch:
        a,c=state(row,"A"),state(row,"C")
        for key in a:
            name=("both" if c[key] else "lost") if a[key] else ("gained" if c[key] else "neither")
            table[key][name]+=1
    return dict(table)


def stratum(batch,summary):
    entry=dict(boards=len({r["board"] for r in batch}),independentSites=len(sites(batch)),
               AtoC=compare(batch,"A","C"),paired=paired(batch))
    for arm in ARMS:
        raw=summary[arm]
        extra=preview(batch,arm)
        require(extra["previewLoss"]==extra["previewNotOffered"]+raw["falseReject"],
                "unexplained preview loss")
        def rate(x,y):
            return raw[x]/raw[y] if raw[y] else None
        rates=dict(accuracy=rate("accurate","cases"),falsePositive=rate("fp","normal"),
                   detection=rate("detected","faults"),location=rate("located","locations"),
                   falseReject=rate("falseReject","correct"),misrepair=rate("misrepair","written"),
                   endToEnd=rate("repaired","faults"))
        if batch and batch[0]["group"]=="residual":
            # An off-target alarm is a miss, even when detected (any alert) increased.
            rates["detection"]=rate("completeLocation","faults")
            extra["residualDetected"]=raw["completeLocation"]
        entry[arm]={**raw,**extra,"rates":rates}
    return entry


def validate_extra(row):
    require(type(row["localOK"]) is bool and (row["local"] or not row["localOK"]),"local score")
    strings(row["local"],"partial")
    require(set(row["local"])<=set(row["edits"]),"undeclared subset")
    for name in ("scan","finalScan"):
        scan=row[name]
        devices=scan["devices"]
        require(len(devices)==scan["scanned"]==len({d["ref"] for d in devices}),"scan count")
        for d in devices:
            require(all(type(d[k]) is bool for k in ("matched","assessed","proof","blocked","validMask")),
                    "mask status")
            require(not d["matched"] or (d["assessed"] and d["proof"]),"masked proof")
        require({"common:"+d["ref"] for d in devices if d["blocked"]}==
                {a["site"] for a in scan["alerts"] if a["block"]},"mask reconciliation")
    require(all(not t["single"] or t["unique"] for t in row["proofs"].values()),"single status")


def check(report):
    require(report["model"]=="gpt-6.2-sol" and report["effort"]=="medium","model identity")
    rows=report["rows"]
    validate_rows(rows)
    groups=split(rows)
    summary={n:{k:outcomes(g,k) for k in ARMS} for n,g in groups.items()}
    require(summary==report["summary"],"published metrics")
    fees=billing(report)
    main=groups["main"]
    layers={name:stratum(groups[name],summary[name]) for name in
            ("main","residual","missing","kind/lost","triple","kind/common",*FLAGS)}
    masks=layers["templateFree"]
    for name,subset in (("sameCandidate",[r for r in main if r["sameCandidate"]]),
                        ("newCandidate",[r for r in main if r["C"]["preview"] and not r["sameCandidate"]])):
        layers[name]=stratum(subset,{k:outcomes(subset,k) for k in ARMS})
    for row in rows:
        validate_extra(row)
    shared=Counter(stage for r in rows for stage in r["shared"])
    reviews=[item for r in main for item in r["arbitration"]]
    scanned=[r["scan"] for r in main]
    audit=dict(scanned=sum(x["scanned"] for x in scanned),
               casesWithAlert=sum(bool(x["alerts"]) for x in scanned),
               casesWithBlock=sum(any(a["block"] for a in x["alerts"]) for x in scanned),
               stopped=sum(r["A"]["written"] and not r["B"]["written"] for r in main),
               objections=len(reviews),cleared=sum(item["cleared"] for item in reviews),
               reviewedCases=sum(bool(r["arbitration"]) for r in main),
               releasedAfterReview=sum(bool(r["arbitration"]) and r["C"]["written"] for r in main))
    reviewed=[r for r in main if r["cf"] is not None]
    cf={k:sum(r["cf"][k] for r in reviewed)
        for k in ("measured","passives","scenarios","usable","skipped","weak")}
    cf.update(previews=len(reviewed),vetoed=sum(bool(r["cf"]["veto"]) for r in reviewed))
    audit.update(assessed=sum(t["assessed"] for r in main for t in r["scan"]["devices"]),
        validMask=sum(t["validMask"] for r in main for t in r["scan"]["devices"]),
        supportedSingle=sum(t["single"] for r in main for t in r["proofs"].values()),
        localPreviews=sum(bool(r["local"]) for r in main),localEquivalent=sum(r["localOK"] for r in main))
    return dict(AtoB=compare(main,"A","B"),BtoC=compare(main,"B","C"),AtoC=compare(main,"A","C"),
                boards=layers["main"]["boards"],independentSites=masks["independentSites"],
                sitesRecovered=masks["C"]["sitesRecovered"],strata=layers,counterfactual=cf,
                writtenBoards=len({r["board"] for r in main if r["C"]["written"]}),
                observedErrors=summary["main"]["C"]["misrepair"],
                branchAudit=audit,guards=dict(Counter(g for r in main if r["A"]["written"] for g in r["guards"])),
                sharedByStage=dict(shared),sharedReferences=sum(shared.values()),
                logicalCalls=fees["calls"]+sum(shared.values()),
                barriers=dict(Counter(g for r in main for g in r["barriers"])),
                fees=fees,allPaidCalls=fees["calls"],usd=fees["usd"])


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file",type=Path)
    args=parser.parse_args()
    print(json.dumps(check(json.loads(args.file.read_bytes())),indent=2,allow_nan=False))
