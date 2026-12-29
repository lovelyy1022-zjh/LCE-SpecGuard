"""Only derived metrics and site-level decisions are published. Raw records stay local."""
from pathlib import Path
import argparse
import json
from batch_flow import confirm,check_inputs,check,obj,sha,stamp,HERE
from recount_bench import summary


def issue(path,value):
    if not path.exists():
        with path.open("x",encoding="utf8",newline="\n") as f:
            f.write(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False)+"\n")
    check(obj(path)==value,"existing release differs")


def redact(root,work):
    confirm(root)
    from grade_receipts import rule,count
    receipt=rule(root)
    receipt["withheld"]=count(root,True)[1]
    inputs=check_inputs(root)
    report=obj(root/"release-report.json")
    check(report["rules"]==stamp(root) and report["source"]==inputs["pair"] and
          report["seal"]==sha((root/"locked.json").read_bytes()),"unsealed result")
    check(report["summary"]==summary(report["rows"]) and
          set(inputs["jobs"])=={r["id"] for r in report["rows"]},"score drift")
    votes={}
    for token,x in report["votes"].items():
        votes["review"+token[:24]]=dict(valid=x["answer"] is not None,stop=x["stop"],context=x["context"],
                                        prompt=x["prompt"],output=x["output"],digest=x["tag"])
    check({v for r in report["rows"] for v in r["reviews"].values()}==set(votes),"audit inventory")
    for r in report["rows"]:
        check(r["reviews"]==obj(root/"loops"/r["id"]/"case.json")["mapping"],"wrong case")
        for k in "ABC":
            check(not r[k]["written"] or votes[r["reviews"][k]]["valid"],"unsigned release")
    report.pop("source")
    report.update(receiptRule=receipt,votes=votes,freeze=sha((root/"freeze.json").read_bytes()))
    issue(HERE/"report.json",report)
    history=obj(work/"paired-history"/"replay.json")
    check(not history["paid"] and len(history["tokens"])==36 and
          history["lock"]==sha((work/"paired-history"/"decisions.json").read_bytes()),"archive replay")
    issue(HERE/"history.json",history)


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("root",type=Path)
    cli.add_argument("work",type=Path)
    args=cli.parse_args()
    redact(args.root,args.work)
