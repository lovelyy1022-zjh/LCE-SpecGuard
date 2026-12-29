"""Grade the sealed alternative run with the same case scorer as the paid protocol."""
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal
import argparse
from pathlib import Path

from trial_inputs import check_inputs,check,sha,save,obj
from trial_flow import confirm,stamp,observations
from trial_score import board,metrics
from limit_calls import sol
from publish_local_review import answers


def grade(root):
    confirm(root)
    inputs=check_inputs(root)
    review,profile=answers(root)
    check(obj(root/"loop-verdicts/local-audit.json")==profile,"unsealed local audit")
    mask=observations(root,"mask")
    raw=(root/"truth"/"manifest.json").read_bytes()
    check(sha(raw)==inputs["seal"],"injection seal")
    manifest=obj(root/"truth"/"manifest.json")
    groups=defaultdict(list)
    check(set(manifest["cases"])==set(mask)==set(review),"case inventory")
    for k,case in manifest["cases"].items():
        usage={n:t["usage"] for n,t in mask[k].items() if t["owner"]==k}
        shared={n:t["owner"] for n,t in mask[k].items() if t["owner"]!=k}
        groups[case["board"]].append(dict(case,id=k,truth=case["sites"],usage=usage,shared=shared))
    with ProcessPoolExecutor(max_workers=5) as workers:
        rows=sum(workers.map(board,[(root,g,manifest) for g in groups.values()]),[])
    rows.sort(key=lambda r:r["id"])
    for row in rows:
        check(any(row[a]["reviewed"] for a in "ABC")==bool(review[row["id"]]),
              "wrong reviewer assignment")
    summary=metrics(rows)
    fees=sol.cost([u for r in rows for u in r["usage"].values()])
    check(sum(Decimal(r["bill"]) for r in rows)==Decimal(fees["usd"]),"total")
    stages={k:sol.cost([r["usage"][k] for r in rows if k in r["usage"]])
            for k in sorted({k for r in rows for k in r["usage"]})}
    confirm(root)
    report=dict(model=sol.MODEL,effort=sol.EFFORT,rates=sol.RATES,localReview=profile,
        fees=fees,stages=stages,rows=rows,summary=summary,
        spice=dict(additionalGroups=sum(x["simulations"] for x in rows)),
        rules=stamp(root),source=inputs["pair"],revision="masked GPT and independent local review",
        baseline="af2abc8 C",seal=sha((root/"locked.json").read_bytes()))
    save(root/"release-report.json",report)
    print(fees,summary["main"],flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    grade(cli.parse_args().root)
