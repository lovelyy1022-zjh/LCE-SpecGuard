"""Check and recount the published redacted ledger. No EDA or models required."""
import json
import sys
from pathlib import Path
from collections import Counter,defaultdict
HERE=Path(__file__).resolve().parent
sys.path.append(str(HERE.parent/"oneside09"))
from recount_single import outcomes,PLAN,require,FLAGS,NORMAL


def validate_rows(rows):
    require(len(rows)==288 and len({r["id"] for r in rows})==288,"cohort")
    boards=defaultdict(lambda:defaultdict(Counter))
    singles,triples=Counter(),Counter()
    classes={}
    for r in rows:
        board,group,kind=r["board"],r["group"],r["kind"]
        boards[board][group][kind]+=1
        truth=r["truth"]
        kinds=[s.partition(":")[0] for s in truth]
        require(len(truth)==len(set(truth)) and sorted(kinds)==sorted(
                [] if kind in NORMAL else kind.split("-")),"case type")
        require(all(type(r[k])==bool for k in FLAGS) and r["commonFault"]==("common" in kinds),
                "classification")
        require(r["freeThrough"]==(r["through"] and r["templateFree"]) and
                r["nonRepeatThrough"]==(r["through"] and r["noPeer"]),"missing stratum")
        lost=[s for s in truth if s.startswith("lost:")]
        if lost:
            label=board,lost[0]
            flags=tuple(r[k] for k in FLAGS if k!="commonFault")
            require(classes.setdefault(label,flags)==flags,"inconsistent missing classification")
            if group=="main":
                if kind=="lost":
                    singles[label]+=1
                if len(truth)==3:
                    triples[label]+=1
        for a in "ABC":
            arm=r[a]
            require(arm["offered"]==(a in r["reviews"]),"review coverage")
            require(not arm["written"] or (arm["offered"] and arm["preview"] and not arm["reasons"]),
                    "unreviewed release")
            require(arm["correct"]==bool(truth and arm["offered"] and arm["previewOK"]) and
                    arm["ok"]==(arm["written"] and arm["correct"]),"incorrect outcome")
            require(arm["commonWritten"]==(arm["commonPreview"] if arm["written"] else 0)
                    and 0<=arm["commonPreview"]<=kinds.count("common"),"common count")
            if arm["written"] and a!="A":
                require(all(x["cleared"] for x in arm["notes"]),"open objection")
        require(all(r["A"][k]==r["B"][k] for k in
            ("offered","preview","previewOK","correct","commonPreview","strict","gap")),"A/B candidates")
        require(r["reviews"].get("A")==r["reviews"].get("B"),"A/B review")
    require(len(boards)==12 and all(dict(b)==PLAN for b in boards.values()),"design strata")
    require(singles==triples and len(singles)==48,"missing site pairs")


def summary(rows):
    validate_rows(rows)
    main=[r for r in rows if r["group"]=="main"]
    groups=dict(main=main,residual=[r for r in rows if r["group"]=="residual"],
        common=[r for r in main if r["commonFault"]],singleCommon=[r for r in main if r["kind"]=="common"],
        missing=[r for r in main if "lost" in r["kind"]],free=[r for r in main if r["templateFree"]],
        singleFree=[r for r in main if r["templateFree"] and r["kind"]=="lost"],
        nonRepeat=[r for r in main if r["noPeer"]],triple=[r for r in main if len(r["truth"])==3])
    return {n:{a:outcomes(g,a) for a in "ABC"} for n,g in groups.items()}


if __name__=="__main__":
    report=json.loads((HERE/"report.json").read_bytes())
    stats=summary(report["rows"])
    require(stats==report["summary"],"aggregate drift")
    print(stats["main"]["C"],stats["residual"]["C"])
