"""Export scored public facts; independently recount outcomes and usage offline."""
import argparse
from collections import Counter
from decimal import Decimal
import json
from pathlib import Path
import re

from field_run import sha, plan, inventory, one, sol, analyze, read, dump
from postcheck import measured, release_holds

# Qualitative source comparison only. Never supplied to the model.
FUNCTION = {"p01":"存储或日志记录", "p02":"HDMI 转显示屏", "p03":"光谱传感",
            "p04":"无线收发", "p05":"光学粒子传感", "p06":"音频编解码",
            "p07":"SAMD21 微控制器开发板", "p08":"音频功率放大", "p09":"气象广播接收",
            "p10":"RP2040 微控制器开发板"}


def must(ok):
    if not ok:
        raise ValueError("audit mismatch")


def counts(rows,field="sites"):
    main = [r for r in rows if r["truth"]]
    good = [r for r in rows if not r["truth"]]
    truth = sum(len(r["truth"]) for r in main)
    hits = sum(bool(r[field]) for r in main)
    false = sum(bool(r[field]) for r in good)
    invalid = sum(not r["valid"] for r in rows)
    return dict(n=len(rows),normal=len(good),defects=len(main),invalid=invalid,
        correct=sum(bool(x["truth"])==bool(x[field]) and (field!="raw" or x["valid"]) for x in rows),
        hits=hits,falseAlerts=false,sites=truth,reportedSites=sum(len(r[field]) for r in rows),
        siteHits=sum(len(set(x["truth"]) & set(x[field])) for x in main),
        anyRight=sum(bool(set(x["truth"]) & set(x[field])) for x in main),
        exactSets=sum(set(x[field])==set(x["truth"]) for x in main))


def recount(rows):
    result = {}
    for group in ("main","residual"):
        sub = [r for r in rows if r["group"]==group]
        final = counts(sub)
        final.update(written=sum(x["written"] for x in sub),
                     fullyRestored=sum(x["restored"] and bool(x["truth"]) for x in sub),
                     misrepair=sum(x["written"] and not x["restored"] for x in sub),
                     review=sum(x["review"] for x in sub))
        result[group] = dict(raw=counts(sub,"raw"),final=final)
    return result


def load(p):
    return json.loads(p.read_bytes(),object_pairs_hook=sol.api._unique)


def compile_report(root,traces):
    result = load(root/"score.json")
    seal = root/"predictions.json"
    must(load(seal)==inventory(root))
    jobs = plan(root)
    must(set(jobs)=={r["case"] for r in result["rows"]})
    rows,examples = [],{}
    for item in result["rows"]:
        name = item["case"]
        src = root/"inbox"/name
        dst = root/"out"/name
        pred = load(dst/"prediction.json")
        r = one(root/"receipts"/(name+".json"),jobs[name],False)
        paid = sol.cost([r["usage"]])
        checks = pred["checks"]
        after = {**checks,**pred.get("post",{}).get("checks",{})}
        ans = r["answer"] or {}
        fn = ans.get("function","")[:220]
        must(not re.search(r"(?i)https?://|sk-[a-z0-9_-]{10}|[a-z0-9._-]+@[a-z0-9_-]+\.|[a-z]:[\\/]",fn))
        board = item["board"]
        if item["group"]=="main" and item["kind"]=="clean":
            _,parts,_ = analyze(read(src))
            examples[board] = dict(expected=FUNCTION.get(board),function=fn,groups=ans.get("rules",[]),
                roles=dict(Counter(c.get("role") or "unassigned" for c in checks.values())),
                measured=measured(parts,ans.get("rules",[])))
        audit = item["boardAudit"]
        holds = []
        if audit["written"]:
            facts,_,_ = analyze(read(dst))
            holds = release_holds(facts,after,ans,changes=pred["sites"])
        must(bool(pred["written"])==audit["written"] and pred["sites"]==item["reported"])
        rows.append(dict(id=name,board=board,kind=item["kind"],group=item["group"],
            truth=item["expected"],raw=pred["raw"],sites=item["reported"],valid=bool(ans),
            written=audit["written"],restored=audit["exact"],remaining=audit["remaining"],
            collateral=audit["collateral"],review=item["review"],draft=item["draft"]["written"],
            draftExact=item["draft"]["exact"],releaseHolds=holds,function=fn,
            checked=sum(c["state"]!="unknown" for c in checks.values()),total=len(checks),
            probeCount=sum(bool(c["test"]) for c in checks.values()),usage=r["usage"],bill=paid["usd"],
            request=r["hash"]))
    native = []
    for folder in traces:
        from trace_call import trace
        receipt = one(folder/"trace-receipt.json",trace(load(folder/"candidates.json")),False)
        must(receipt["answer"]==load(folder/"gpt.json"))
        native.append(dict(request=receipt["hash"],usage=receipt["usage"],
                           proposed=len(receipt["answer"]["actions"])))
    stats = {k:v for k,v in result.items() if k!="rows"}
    doc = dict(version=1,model=sol.MODEL,effort=sol.EFFORT,plan=sha((root/"plan.json").read_bytes()),
               predictions=sha(seal.read_bytes()),freeze=load(root/"plan.json")["code"],rates=sol.RATES,
               summary=recount(rows),details=stats,examples=examples,native=native,rows=rows,
               billing={k:sol.cost([x["usage"] for x in arr]) for k,arr in
                   (("blind",rows),("native",native),("total",rows+native))})
    verify(doc)
    return doc


def verify(doc):
    rows = doc["rows"]
    must(len(set(r["id"] for r in rows))==len(rows))
    must(all(r["group"] in ("main","residual") and 0<=r["checked"]<=r["total"] and
             (not r["restored"] or r["written"]) for r in rows))
    must(doc["summary"]==recount(rows))
    for group,summary in doc["summary"].items():
        other = doc["details"] if group=="main" else doc["details"]["residual"]
        for k,v in summary["final"].items():
            if k not in ("invalid","anyRight"):
                must(v==other[k])
    native = doc["native"]
    must(doc["rates"]==sol.RATES)
    for name,group in (("blind",rows),("native",native),("total",rows+native)):
        must(doc["billing"][name]==sol.cost([r["usage"] for r in group]))
    must(all(sol.cost([r["usage"]])["usd"]==r["bill"] for r in rows))
    must(sum(Decimal(r["bill"]) for r in rows)==Decimal(doc["billing"]["blind"]["usd"]))


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("report",type=Path)
    p.add_argument("--export",type=Path)
    p.add_argument("--trace",action="append",type=Path,default=[])
    a = p.parse_args()
    if a.export:
        data = compile_report(a.export,a.trace)
        with a.report.open("x",encoding="utf8",newline="\n") as f:
            json.dump(data,f,indent=1,ensure_ascii=False,allow_nan=False)
            f.write("\n")
    doc = load(a.report)
    verify(doc)
    print(dump(doc["summary"]))
    print(dump(doc["billing"]))
