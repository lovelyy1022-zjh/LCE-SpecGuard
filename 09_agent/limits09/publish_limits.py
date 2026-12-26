"""Offline evidence checks and explicit, redacted export after independent grading."""
import argparse
from pathlib import Path
from collections import Counter
from limit_calls import obj, check, one, sol
from limit_inputs import save, sha, core
from limit_driver import repair_lock, verify, checklock, final_snapshot
from limit_score import verify_report
from nominal_engine import estimates, TASK
from intent_engine import GOAL
from scorecard import summarize
import json


def audit(root,report):
    verify_report(report)
    check(repair_lock(root)==report["repair"],"repair stamp")
    cases=verify(root)
    check(obj(root/"sealed.json")==final_snapshot(root),"sealed outputs")
    check(report["revision"]==obj(root/"revision.json"),"version")
    check(report["seal"]==sha((root/"sealed.json").read_bytes()),"decision digest")
    for phase in (False,True):
        checklock(root,phase)
    masks=Counter()
    options=Counter()
    identities=Counter()
    distinct={}
    for row in report["rows"]:
        k=row["id"]
        for stage,u in row["usage"].items():
            d=root/("revised" if stage in ("audit","post") else "working")/k
            raw=cases[k] if stage=="first" else (d/stage).read_bytes()
            receipt=one(root/(stage+"-receipts")/(k+".json"),raw,False)
            check(u==receipt["usage"],"token record mismatch")
            identities[receipt["snapshot"]]+=1
            distinct.setdefault(stage,set()).add(sha(raw))
            if stage.startswith("board"):
                from blindwide import targets as covered
                refset=covered(raw)
                part=next(x for x in row["batches"] if x["stage"]==stage)
                check(sorted(refset)==part["targets"],"unexpected wide mask")
                continue
            if stage not in ("masked","options"):
                continue
            messages=json.loads(raw)["messages"]
            check(len(messages)==2 and messages[0]==dict(role="system",content=TASK if stage=="masked" else GOAL),"mask instructions")
            facts=json.loads(messages[1]["content"])
            check(set(facts)=={"devices","visible","masked"},"unexpected field")
            check(all(len(r)==3 and len(r[2])==2 for r in facts["masked"]),"target projection")
            targets={r[0] for r in facts["masked"]}
            check(not targets.intersection(r[0] for r in facts["visible"]),"target values exposed")
            answer=receipt["answer"] or {}
            if stage=="options":
                refs=[a["ref"] for a in answer.get("rows",[])]
                options.update(dict(calls=1,targets=len(targets),empty=int(not refs),
                        missing=len(targets-set(refs)),extra=len(set(refs)-targets),
                        repeated=len(refs)-len(set(refs))))
                continue
            replies=answer.get("estimates",[])
            refs=[a["ref"] for a in replies]
            masks.update(dict(calls=1,targets=len(targets),empty=int(not replies),
                missing=len(targets-set(refs)),extra=len(set(refs)-targets),
                repeated=len(refs)-len(set(refs)),insufficient=sum(a["basis"]=="insufficient" for a in replies),
                acceptedEstimates=len(estimates(answer,targets)),
                incompatible=sum(t.get("issue")=="role mismatch" for t in row["trials"])))
    for stage in distinct:
        folder=root/(stage+"-receipts")
        done={f.stem for f in folder.glob("*.json")}
        check(done=={f.stem for f in folder.glob("*.started")}==
              {r["id"] for r in report["rows"] if stage in r["usage"]},"unresolved call")
    return dict(options=dict(options),masks=dict(masks),snapshots=dict(identities),
                different={k:len(v) for k,v in distinct.items()},
                code=core())


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("--export",type=Path)
    args=cli.parse_args()
    data=obj(args.root/"results.json")
    data["audit"]=audit(args.root,data)
    print({k:v for k,v in data["audit"].items() if k!="code"})
    if args.export:
        if args.export.exists() or args.export.is_symlink():
            cli.error("export destination already exists")
        summarize(data["rows"])
        save(args.export,data)
        check(obj(args.export)==data,"publication mismatch")
