"""Verify paired tests, subgroup membership, release decisions and shared usage offline."""
import argparse
from collections import Counter,defaultdict
from pathlib import Path
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent.parent/"oneside09"))
from recount_single import (ARMS, FLAGS, NORMAL, PLAN, strings, require, count, billing, split,
                            compare, stratum, outcomes)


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
        strings(arm["reasons"],"reasons")
        require(type(arm["reviewed"]) is bool,"audit indicator")
        require(not arm["written"] or (arm["reviewed"] and not arm["reasons"]),"missing authority")
        if row["group"]=="residual" and k=="A":
            require(set(row["probe"])<=set(arm["sites"]),"missing independent probe")
    a,b,c=(row[k] for k in ARMS)
    for field in ("preview","previewOK","strict","offered","correct","commonPreview","gap"):
        require(a[field]==b[field],"changed B candidate")
    require(b["sites"]==c["sites"],"independent detector mismatch")
    require(not b["written"] or a["written"],"scan-only arm added a release")
    require(not c["written"] or not row["blocked"],"residual promoted")
    require(row["census"]==row["inputDevices"] and row["scanned"]<=row["census"],"coverage drift")
    for k in ("advice","remainingAdvice","local","localHits","edits","decoded","compatible","disputes"):
        strings(row[k],k)
    partial=set(row["local"])
    require(set(row["localHits"])<=partial<=set(row["edits"]),"unaudited partial")
    require(set(row["localHits"])<=set(row["truth"]),"off-target partial")
    require(not row["localOK"] or partial,"missing local board")
    if row["rebuilt"]:
        require(partial and partial==set(row["edits"]) and row["localOK"]==c["previewOK"],
                "rebuilt transaction drift")
    if c["written"] and not any(s.startswith("lost:") for s in row["edits"]):
        require(row["rebuilt"],"incomplete local authorization")
    require(set(row["compatible"])<=set(row["decoded"]),"unsigned order")
    require(all("common:"+r in row["truth"] for r in row["compatible"]),"nominal site")
    for k in ARMS:
        gap=row[k]["gap"]
        if gap:
            require(row[k]["preview"] and any(t.startswith("lost:") for t in row["truth"]),"gap membership")
            require(not gap["both"] or gap["geometry"] and gap["nominal"],"gap evidence")


def stats(rows):
    counter=Counter()
    for x in rows:
        local=set(x["local"])
        old=set(x["previousLocal"])
        if "sameNewLocal" in x:
            require(not x["sameOldLocal"] or (old and x["C"]["written"]),"invalid prior file link")
            require(not x["sameNewLocal"] or (local and x["C"]["written"]),"invalid current file link")
            require(not x["rebuilt"] or x["sameNewLocal"]==x["C"]["written"],"rebuilt file mismatch")
            counter.update(samePrior=x["sameOldLocal"],
                           promotedPrior=x["sameOldLocal"] and not x["A"]["written"],
                           restoredPrior=x["sameOldLocal"] and not x["A"]["written"] and x["C"]["ok"],
                           sameCurrent=x["sameNewLocal"])
        counter.update(inputDevices=x["inputDevices"],scanned=x["scanned"],
                       suggestions=len(x["remainingAdvice"]),advised=bool(x["remainingAdvice"]),
                       normalAdvised=not x["truth"] and bool(x["remainingAdvice"]),
                       edits=len(x["edits"]),partial=len(local),localCases=bool(local),
                       hits=len(x["localHits"]),localOK=x["localOK"],rebuilt=x["rebuilt"],
                       escalated=x["rebuilt"] and x["C"]["written"],
                       recovered=x["rebuilt"] and x["C"]["ok"],
                       previousKept=bool(old),
                       priorLocalReleased=bool(old and not x["A"]["written"] and x["C"]["written"]),
                       priorLocalCorrect=bool(old and not x["A"]["written"] and x["C"]["ok"]),
                       decoded=len(x["decoded"]),disputes=len(x["disputes"]),
                       exactTarget=len(x["compatible"]),qualified=len(x["qualified"]),
                       simulations=x["simulations"])
        for arm in ARMS:
            gap=x[arm]["gap"] or {}
            for k in ("inserted","geometry","nominal","both"):
                counter[arm+"_"+k]+=int(gap.get(k,False))
    return dict(counter)


def range_pp(rows):
    """Leave one project out. A missing denominator stays undefined."""
    ans=defaultdict(list)
    for board in sorted({r["board"] for r in rows}):
        subset=[r for r in rows if r["board"]!=board]
        t=stratum(subset,{k:outcomes(subset,k) for k in ARMS})
        for key,x in t["A"]["rates"].items():
            y=t["C"]["rates"][key]
            if x is not None and y is not None:
                ans[key].append(round(100*(y-x),4))
    return {k:[len(v),min(v),max(v)] for k,v in ans.items() if v}


def audit_local(report):
    if "localReview" not in report:
        require(any(k.startswith("review") for k in report["stages"]) or
                not any(r[k]["reviewed"] for r in report["rows"] for k in ARMS),
                "missing review evidence")
        return
    import re
    local=report["localReview"]
    require(local["model"]=="qwen3:4b" and not local["think"],"local model protocol")
    receipts=local["receipts"]
    require(set(receipts)==set(local["requests"]) and len(receipts)==local["unique"],"local inventory")
    require(all(k.startswith("mask") for k in report["stages"]),"mixed costs")
    known={x["id"]:x for x in report["rows"]}
    assigned=Counter()
    for token,record in receipts.items():
        require(re.fullmatch("[0-9a-f]{24}",token) and
                re.fullmatch("[0-9a-f]{64}",record["responseSHA256"]) and
                re.fullmatch("[0-9a-f]{64}",local["requests"][token]),
                "receipt identity")
        require(type(record["valid"]) is bool and record["cases"] and
                count(record["input"]) and record["input"]>0 and count(record["output"]),"local usage")
        for key in record["cases"]:
            require(key in known and any(known[key][k]["reviewed"] for k in ARMS),"orphan review")
            assigned[key]+=1
    require(sum(assigned.values())==local["logical"] and
            set(assigned)=={r["id"] for r in report["rows"] if any(r[k]["reviewed"] for k in ARMS)},
            "local coverage")
    require(local["abortedPaidAttempts"] in (0,local["unique"]),"partial paid results")


def check(report):
    audit_local(report)
    rows=report["rows"]
    validate_rows(rows)
    fees=billing(report)
    groups=split(rows)
    all_counts={name:{k:outcomes(group,k) for k in ARMS} for name,group in groups.items()}
    require(report["summary"]==all_counts,"score mismatch")
    result={name:dict(stratum(group,all_counts[name]),extra=stats(group))
            for name,group in groups.items()}
    m=groups["main"]
    return dict(fees=fees,logical=fees["calls"]+sum(len(r["shared"]) for r in rows),
                AtoB=compare(m,"A","B"),BtoC=compare(m,"B","C"),AtoC=compare(m,"A","C"),
                byProject=range_pp(m),strata=result)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file",type=Path)
    args=parser.parse_args()
    print(json.dumps(check(json.loads(args.file.read_bytes())),indent=2,allow_nan=False))
