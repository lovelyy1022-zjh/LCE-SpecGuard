"""Independent standard-library recomputation of outcomes, costs and paired changes."""
from collections import Counter
from decimal import Decimal as D
import argparse
import json
from pathlib import Path


def require(cond,message):
    if not cond:
        raise ValueError(message)


def outcomes(rows,k):
    c=Counter()
    types=Counter()
    hits=Counter()
    for r in rows:
        g=set(r["truth"])
        v=r[k]
        s=set(v["sites"])
        require(len(s)==len(v["sites"]) and len(g)==len(r["truth"]),"repeated site")
        require(v["offered"] or not (v["written"] or v["correct"]),"invalid candidate")
        require(v["ok"]==(v["written"] and v["correct"] and bool(g)),"outcome")
        c.update(cases=1,normal=not g,faults=bool(g),accurate=bool(g)==bool(s),
                 detected=bool(g and s),fp=bool(s and not g),
                 locations=len(g),reported=len(s),located=len(s&g),
                 completeLocation=bool(g) and g<=s,
                 offered=v["offered"],correct=v["correct"],written=v["written"],
                 normalWrites=v["written"] and not g,misrepair=v["written"] and not v["ok"],
                 repaired=v["ok"],falseReject=v["correct"] and not v["written"])
        for site in g:
            name=site.split(":")[0]
            types[name]+=1
            hits[name]+=site in s
    return dict(c,types={t:[n,types[t]] for t,n in hits.items()})


def cost(usage,rates):
    p=usage["prompt"]
    y=usage["completion"]
    a,b=usage["cached"],usage["write"]
    require(0<=a+b<=p<=272000 and 0<=usage["reasoning"]<=y<=3072,"usage")
    return sum(D(rates[k])*v for k,v in
        (("input",p-a-b),("cached",a),("write30m",b),("output",y)))/1000000


def compare(rows,k,l):
    out=Counter()
    for r in rows:
        a,b=r[k],r[l]
        if a["written"] and not b["written"]:
            out["lostCorrect" if a["ok"] else "stoppedWrong"]+=1
        if not a["written"] and b["written"]:
            out["extraCorrect" if b["ok"] else "extraWrong"]+=1
        if a["written"] and b["written"] and a["ok"]!=b["ok"]:
            out["corrected" if b["ok"] else "degraded"]+=1
    return dict(out)


def check(report):
    rows=report["rows"]
    require(len(rows)==len({r["id"] for r in rows})==288,"case count")
    main=[r for r in rows if r["group"]=="main"]
    res=[r for r in rows if r["group"]=="residual"]
    masks=[r for r in main if r["templateFree"]]
    boards={r["board"] for r in rows}
    require(len(boards)==12,"board count")
    for board in boards:
        for subset,counts in ((main,(20,17)),(res,(4,3))):
            part=[r for r in subset if r["board"]==board]
            require((len(part),sum(bool(r["truth"]) for r in part))==counts,"cases per design")
    bygroup=dict(main=main,residual=res,templateFree=masks,
                 triple=[r for r in main if len(r["truth"])==3],
                 missing=[r for r in main if any(s.startswith("lost:") for s in r["truth"])])
    for r in main:
        bygroup.setdefault("board/"+r["board"],[]).append(r)
        bygroup.setdefault("kind/"+r["kind"],[]).append(r)
    require(len(bygroup["triple"])==48 and len(bygroup["missing"])==120,"injections")
    actual={n:{k:outcomes(g,k) for k in "ABC"} for n,g in bygroup.items()}
    require(actual==report["summary"],"case summary")
    ordered=Counter()
    ledger=Counter()
    for row in rows:
        a,b,c=(row[k] for k in "ABC")
        require(a["sites"]==b["sites"] and a["correct"]==b["correct"] and
                b["written"]==(a["written"] and not row["guards"]),"gate")
        require(not c["written"] or (not row["barriers"] and c["ok"]==row["previewOK"]),"C safety")
        if row["preserved"]:
            require(not c["written"] or b["written"],"unverified override")
        if row["group"]=="residual":
            require(all(set(row["probe"])<=set(row[k]["sites"]) for k in "ABC"),"probe")
        amount=D(0)
        for stage,u in row["usage"].items():
            amount+=cost(u,report["rates"])
            ordered[stage]+=1
            ledger.update(u)
        require(amount==D(row["bill"]),"case bill")
    require(sum(ordered.values())==report["fees"]["calls"] and
            all(n==report["fees"][m] for m,n in ledger.items()) and
            sum(D(r["bill"]) for r in rows)==D(report["fees"]["usd"]),"total bill")
    require(ordered=={k:x["calls"] for k,x in report["stages"].items()},"receipts")
    bysite=lambda batch:{(r["board"],s) for r in batch for s in r["truth"] if s.startswith("lost:")}
    firm=[r for r in main if r["C"]["written"]]
    return dict(AtoB=compare(main,"A","B"),BtoC=compare(main,"B","C"),
        independentSites=len(bysite(masks)),
        sitesRecovered=len(bysite([r for r in masks if r["C"]["ok"]])),
        deviceModes=dict(Counter(v["mode"] for r in main for v in r["devices"])),
        guards=dict(Counter(g for r in main if r["A"]["written"] for g in r["guards"])),
        barriers=dict(Counter(g for r in main for g in r["barriers"])),
        writtenBoards=len({r["board"] for r in firm}),
        observedErrors=sum(not r["C"]["ok"] for r in firm),
        allPaidCalls=sum(ordered.values()),usd=report["fees"]["usd"])


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("file",type=Path)
    args=p.parse_args()
    print(json.dumps(check(json.loads(args.file.read_bytes())),indent=2))
