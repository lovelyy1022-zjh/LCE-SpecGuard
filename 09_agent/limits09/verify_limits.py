"""Independent, offline A/B/C recount. Reads the public ledger only."""
from pathlib import Path
from collections import Counter
import argparse
import json
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"arbiter09"))
import verify_arbiter as base
from paired_arbiter import breakdown

require=base.require


def decision(row,branch):
    if branch=="corrected":
        return row["patched"]
    return row[branch]["written"]


def score(rows,branch):
    candidate="candidate" if branch=="final" else "previousCandidate"
    offered=[r for r in rows if r[candidate]["written"]]
    released=[r for r in rows if decision(r,branch)]
    require(all(r[candidate]["written"] for r in released),"release without candidate")
    correct=[r for r in offered if r[candidate]["ok"] and r["truth"]]
    good=sum(decision(r,branch) for r in correct)
    n=sum(bool(r["truth"]) for r in rows)
    bad=sum(not r[candidate]["ok"] for r in released)
    return dict(faults=n,offered=len(offered),correct=len(correct),falseReject=len(correct)-good,
                released=len(released),ok=good,bad=bad,strict=sum(r[candidate]["strict"] for r in released),
                cleanWrites=sum(not r["truth"] for r in released),
                falseRejectPct=base.pct(len(correct)-good,len(correct)),misrepairPct=base.pct(bad,len(released)),
                recoveredPct=base.pct(good,n))


def paired(rows,a,b):
    out=Counter()
    for r in rows:
        x,y=decision(r,a),decision(r,b)
        if x and y:
            old_ok=r["previousCandidate"]["ok"]
            new_ok=r["candidate"]["ok"] if b=="final" else old_ok
            if old_ok!=new_ok:
                out["wrongToCorrect" if new_ok else "correctToWrong"]+=1
            continue
        if not x and not y:
            continue
        c="candidate" if (y and b=="final") or (x and a=="final") else "previousCandidate"
        out[("added" if y else "withdrawn")+("Correct" if r[c]["ok"] else "Wrong")]+=1
    return dict(out)


def summarize(rows):
    out={stage:score(rows,stage) for stage in ("control","corrected","final")}
    out["adjustedGate"]=paired(rows,"control","corrected")
    out["solverAndReview"]=paired(rows,"corrected","final")
    return out


def audit(data):
    result=base.recount(data)
    rows=data["rows"]
    main=[r for r in rows if r["group"]=="main"]
    residual=[r for r in rows if r["group"]=="residual"]
    for r in rows:
        require(type(r["patched"])==bool and r["patched"]==r["priorGate"].get("patched",False),"prior gate")
        require(set(r["parameters"])==set(r["wide"]),"incomplete per-part computation")
        if r["final"]["written"]:
            require(r["independent"]["patched"] and not r["independent"]["veto"],"independent review")
            require(not r["independent"]["after"]["sites"],"remaining fault")
    groups=dict(main=main,residual=residual,triple=[r for r in main if len(r["truth"])==3])
    for key in ("common","missing","noPeer","templateFree","strictPeer"):
        groups[key]=[r for r in main if r[key]]
    for key in ("lost","lost-value-open","lost-common-open"):
        groups[key]=[r for r in main if r["kind"]==key]
    controls={k:summarize(g) for k,g in groups.items()}
    require(len({r["board"] for r in groups["templateFree"]})==12,"template group")
    for k in ("control","final"):
        for m in ("main","residual","triple"):
            for f in ("ok","bad","strict"):
                require(controls[m][k][f]==data["summary"][m][k][f],"outcome mismatch")
    bounds=[x for r in main for x in r["parameters"].values()]
    trials=[t["limits"] for r in main for t in r["trials"] if "limits" in t]
    screening={}
    for key,g in (("main",main),("residual",residual)):
        screening[key]=dict(
            located=sum(len(set(r["truth"])&set(r["inputReview"]["sites"])) for r in g),
            fp=sum(bool(r["inputReview"]["sites"]) and not r["truth"] for r in g),
            checks=sum(bool(r["independent"]) for r in g),
            veto=sum(bool(r["independent"].get("veto")) for r in g),
            heldCorrect=sum(bool(r["independent"].get("veto") and r["independent"].get("patched")) and r["candidate"]["ok"] for r in g),
            heldBad=sum(bool(r["independent"].get("veto") and r["independent"].get("patched")) and not r["candidate"]["ok"] for r in g))
    result.update(controls=controls,paired=breakdown(rows),screening=screening,
      bounds=dict(total=len(bounds),bounded=sum(bool(p["modes"]) for p in bounds),
        violations=sum(p["violation"] for p in bounds),
        modes=dict(Counter(s for p in bounds for s in p["modes"])),
        trials=len(trials),constrainedTrials=sum(bool(t["modes"]) for t in trials),
        supported=sum(bool(t["supported"]) for t in trials)))
    return result


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("report",type=Path)
    cli.add_argument("--out",type=Path)
    args=cli.parse_args()
    result=audit(json.loads(args.report.read_bytes()))
    if args.out:
        with args.out.open("x",encoding="utf8") as f:
            json.dump(result,f,sort_keys=True,allow_nan=False,separators=(",",":"))
            f.write("\n")
    for k in ("old","new"):
        print(k,result["all"]["main"][k]["pct"],result["all"]["residual"][k]["pct"]["localization"])
    print(result["controls"]["main"])
    print(result["controls"]["templateFree"],result["controls"]["triple"]["final"])
    print(result["bounds"],result["fees"]["total"])
