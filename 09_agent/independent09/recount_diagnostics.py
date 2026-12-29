"""Compare public warnings, the independent gate and case-level effects of abstention."""
from collections import Counter
from pathlib import Path
import argparse
import json
from recount_trial import check


def inspect(report):
    check(report)
    counters=Counter()
    reasons=Counter()
    boards={}
    for r in report["rows"]:
        a,b,c=[r[key] for key in "ABC"]
        if r["group"]!="main":
            continue
        count=boards.setdefault(r["board"],Counter())
        truth=set(r["truth"])
        old=set(a["sites"])
        new=set(c["sites"])
        alarms=set(r["residual"])
        investigate=alarms | new | set(r["remainingAdvice"])
        count.update(damaged=bool(truth),unchanged=not truth,oldFP=not truth and bool(old),
                     fp=not truth and bool(new),scanned=bool(alarms),reported=bool(new),
                     oldHits=len(truth & old),hits=len(truth & new),locations=len(truth),
                     wrong=c["written"] and not c["ok"],success=c["ok"])
        counters.update(extraTrue=len((new-old)&truth),extraFalse=len((new-old)-truth),
                        lostTrue=len((old-new)&truth),lostFalse=len((old-new)-truth),
                        aloneReports=len(alarms),
                        investigationHits=len(investigate&truth),
                        normalInspections=not truth and bool(investigate),
                        inspectHits=len(alarms & truth),inspectOnClean=not truth and bool(alarms),
                        entryCount=r["census"],entryRated=r["scanned"],exitCount=r["inspected"],
                        newNominal=c["commonWritten"],oldNominal=a["commonWritten"],
                        witness=bool(r["geometric"]["materialized"]),
                        previewInverted=c["previewOK"],notSubmitted=c["previewOK"] and not c["offered"],
                        rejectedGood=c["correct"] and not c["written"],
                        recoveredAbstention=not b["written"] and c["ok"],
                        wrongAbstention=not b["written"] and c["written"] and not c["ok"])
        if a["written"]:
            uncorrected=truth-set(r["previousLocal"])
            issues=set(r["blocked"])
            # Only a byte-identical A/C candidate can establish which old defect was blocked.
            if r.get("sameCandidate") is True:
                counters.update(previousResiduals=len(uncorrected),identified=len(uncorrected&issues),
                                previousResidualBoards=bool(uncorrected),
                                allIdentified=bool(uncorrected) and uncorrected<=issues)
            if not b["written"]:
                counters["lostGood" if a["ok"] else "stoppedWrong"]+=1
        if c["correct"] and not c["written"]:
            reasons.update(c["reasons"])
    return dict(overall=dict(counters),rejections=dict(reasons),
                projects={k:dict(v) for k,v in sorted(boards.items())})


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("report",type=Path)
    print(json.dumps(inspect(json.loads(cli.parse_args().report.read_bytes())),indent=2))
