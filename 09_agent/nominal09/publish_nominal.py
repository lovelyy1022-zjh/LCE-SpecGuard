"""Publish only redacted outcomes, component votes and aggregate usage, never CAD or prompts."""
import argparse
import json
from pathlib import Path
from nominal_flow import confirm,obj,check,HERE,sha,stamp,check_inputs,observations
from recount_nominal import recount,agreement


def redact(v):
    out=dict(count=v["count"],changes=v["changes"])
    for side in ("first","second"):
        x=v[side]
        out[side]=dict(valid=x["answer"] is not None,
                       **{k:x[k] for k in ("key","labels","input","output","stop")})
    return out


def issue(path,value):
    if not path.exists():
        with path.open("x",encoding="utf8",newline="\n") as f:
            f.write(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False)+"\n")
    check(obj(path)==value,"published result differs")


def publish(root):
    confirm(root)
    report=obj(root/"release-report.json")
    check(report["rules"]==stamp(root) and report["source"]==check_inputs(root)["pair"]
          and report["seal"]==sha((root/"locked.json").read_bytes()),"invalid seal")
    grouped,votes=observations(root)
    check(votes==report["votes"],"invalid votes")
    for row in report["rows"]:
        check(set(grouped[row["id"]])==set(row["reviews"].values()),"request assignment")
        result=obj(root/"loop-verdicts"/(row["id"]+".json"))
        for k in "ABC":
            check(row[k]["written"]==result[k]["accepted"],"promotion drift")
    report.pop("source")
    report["votes"]={"review"+key[:24]:redact(x) for key,x in votes.items()}
    report["order"]=agreement(report["votes"])
    report["freeze"]=sha((root/"freeze.json").read_bytes())
    recount(report)
    issue(HERE/"report.json",report)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    publish(parser.parse_args().root)
