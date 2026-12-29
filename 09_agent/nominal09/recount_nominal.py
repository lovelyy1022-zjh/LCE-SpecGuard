"""Recount the published copies and both directions of each permutation, no model calls."""
from collections import Counter
import json
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
sys.path.append(str(HERE.parent/"arbscan09"))
from recount_bench import summary,require


def agreement(votes):
    total=Counter(unique=len(votes),valid=0,components=0,comparable=0,stable=0,boards=0)
    matrix=Counter()
    for v in votes.values():
        a,b=v["first"],v["second"]
        total["components"]+=v["count"]
        for item in (a,b):
            total["inputTokens"]+=item["input"]
            total["outputTokens"]+=item["output"]
            labels=item["labels"]
            if labels is not None:
                require(len(labels)==v["count"] and all(x in
                      {"clear","open","lost","common","value","uncertain"} for x in labels.values()),"coverage")
                total["valid"]+=1
        if a["labels"] is None or b["labels"] is None:
            require(v["changes"] is None,"invalid response counted as a match")
            continue
        x,y=a["labels"],b["labels"]
        require(set(x)==set(y),"component inventory")
        diff=sorted(r for r in x if x[r]!=y[r])
        require(diff==v["changes"],"order record")
        matrix.update(x[r]+" -> "+y[r] for r in x)
        total.update(comparable=len(x),stable=len(x)-len(diff),boards=not diff)
    return dict(total,transitions=dict(matrix))


def recount(data):
    rows=data["rows"]
    require(summary(rows)==data["summary"],"outcomes changed")
    require(agreement(data["votes"])==data["order"],"position measurement changed")
    require({t for r in rows for t in r["reviews"].values()}==set(data["votes"]),"review records")
    for r in rows:
        info=r["untouched"]
        require((info is not None)==r["C"]["offered"],"independent coverage")
        if info is not None:
            require(dict(Counter(info["states"].values()))==info["counts"],"nominal tally")
            require(info["complete"]==all(x=="match" for x in info["states"].values()),"exact matches")
            require(not (r["C"]["written"] and info["holds"]),"independent veto")
        for a in "ABC":
            if not r[a]["written"]:
                continue
            record=data["votes"][r["reviews"][a]]
            require(record["first"]["valid"] and (a=="A" or record["second"]["valid"]),"unreviewed")
        require(not r["B"]["written"] or r["A"]["written"],"second vote bypassed first")
    return data["summary"]


if __name__=="__main__":
    report=json.loads((HERE/"report.json").read_bytes())
    counts=recount(report)
    print(counts["main"]["C"],counts["residual"]["C"],report["order"])
