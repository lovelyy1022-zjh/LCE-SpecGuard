"""Inspect a pair of EAGLE files. Always emit a manual-review copy, never write the source."""
import argparse
import json
from pathlib import Path
from batch_inputs import check,packets,read,save,sha
from batch_run import prepare_case,origin,objection,scan,joint,chain
from solve_design import pair
from review_guard import checklist
from limit_calls import one,sol
from compact_review import project,collect,decode


def vote(raw,folder,mode):
    if mode=="local":
        item=collect({sha(raw):dict(raw=raw)},folder,True)[sha(raw)]
        return item["answer"],dict(engine="local",prompt=item["prompt"],output=item["output"])
    check(mode=="gpt","invalid reviewer")
    body,index=project(raw)
    check(0<len(body)<50000,"oversize GPT review")
    path=folder/(sha(body)+".json")
    item=one(path,body,True)
    return decode(index,item["answer"]),dict(engine=sol.MODEL,usage=item["usage"])


def inspect(source,output,mode="none"):
    source=Path(source).resolve(strict=True)
    output=Path(output)
    check(mode in ("none","local","gpt"),"unsupported reviewer")
    check(output.parent.is_dir() and not output.exists() and not output.is_symlink() and
          not output.resolve().is_relative_to(source),"fresh separate destination required")
    data=pair(source)
    initial=origin(data,{k:dict(answer=None) for k in packets(data)})
    output.mkdir()
    work=output/"transaction"
    work.mkdir()
    case=prepare_case(data,initial,work,output/"physics")
    plan=case["C"]["plan"]
    report=dict(disposition="manual",sites=plan["claims"],advice=case["C"]["suggestions"],
        entry=case["entry"],orders=case["orders"],edits=plan["edits"],local=case["C"]["local"],
        pending=plan["barriers"],model=None,audit=None,preview=None)
    if report["local"]:
        check(joint.verified(data,read(work/"joint/local"),report["local"]),"local transaction drift")
    state=read(work/"candidate") if plan["preview"] else data
    report["after"]=scan.census(state,case["estimates"])
    if plan["preview"]:
        report["preview"]="transaction/candidate"
    raw=answer=None
    if mode!="none" and "C" in case["mapping"]:
        key=case["mapping"]["C"]
        raw=(work/key).read_bytes()
        check(chain.inspection(state)[0]==raw and case["requests"][key]==sha(raw),"projection changed")
        check(pair(source)==data,"changed input")
        answer,report["model"]=vote(raw,output/"review",mode)
        check(state==read(work/"candidate"),"changed preview")
        approved,blocks,notes=objection.resolve(data,state,case["C"],answer,report["after"])
        report["audit"]=dict(experimentalPass=approved,reasons=blocks,notes=notes,valid=answer is not None)
    if plan["preview"]:
        report.update(checklist(state,case["C"],raw,answer))
    report["wholeBoardRelease"]=False
    check(pair(source)==data,"source changed")
    save(output/"manual.json",report)
    return report


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    cli.add_argument("source",type=Path)
    cli.add_argument("output",type=Path)
    cli.add_argument("--review",choices=("none","local","gpt"),default="none",
        help="gpt explicitly authorizes sending the projected candidate circuit for one paid review")
    args=cli.parse_args()
    result=inspect(args.source,args.output,args.review)
    print(json.dumps(result,ensure_ascii=False,indent=2))
