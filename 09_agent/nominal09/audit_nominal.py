"""Create inspectable EAGLE copies only. The input directory is never a write target."""
import argparse
import json
from pathlib import Path
from nominal_inputs import packets,read,save,check,sha
from nominal_run import origin,prepare_case,nominal,scan,assess,read_only_job
from solve_design import pair
from procure import purchase
from limit_calls import one,sol
from exclusive_vote import build,decode,canonical,collect,chain


def cloud(raw,folder):
    # Explicit opt-in by the CLI user. Two orderings, no provider fallback.
    votes={}
    for key,flip in (("first",False),("second",True)):
        request,order,codes=build(raw,flip)
        body=sol.body(dict(messages=request["messages"],format=request["format"]))
        check(0<len(body)<50000,"oversize request")
        receipt=one(folder/(sha(body)+".json"),body,True)
        labels=decode(receipt["answer"],order,codes)
        votes[key]=dict(labels=labels,answer=canonical(raw,labels),usage=receipt["usage"])
    return votes


def inspect(source,output,mode="none",procurement=None,board=None):
    source=Path(source).resolve(strict=True)
    output=Path(output)
    check(bool(procurement)==bool(board),"provide both the purchasing project and its board key")
    check(mode in ("local","none","gpt"),"invalid mode")
    check(not output.is_symlink() and not output.exists() and output.parent.is_dir() and
          not output.resolve().is_relative_to(source),"fresh separate destination required")
    if procurement:
        check(not output.resolve().is_relative_to(Path(procurement).resolve()),"separate evidence required")
    original=pair(source)
    bundle=purchase.load_bundle(Path(procurement),board) if board else None
    supply=purchase.inspect(original,bundle) if bundle else {}
    output.mkdir()
    refs=purchase.repair(original,bundle,output/"purchasing") if bundle else []
    data=read(output/"purchasing") if refs else original
    work=output/"transaction"
    work.mkdir()
    initial=origin(data,{k:dict(answer=None) for k in packets(data)})
    with read_only_job():
        case=prepare_case(data,initial,work,output/"physics")
    branch=case["C"]
    plan=branch["plan"]
    state=read(work/"upgraded") if plan["preview"] else data
    fresh=nominal.inspect(state)
    comparison=nominal.unchanged(case["pre"],fresh,plan["edits"]) if plan["preview"] else None
    report=dict(wholeBoardRelease=False,procurement=supply,procurementEdits=refs,sites=plan["claims"],
        pending=plan["barriers"],candidate="transaction/upgraded" if plan["preview"] else None,
        edits=plan["edits"],before=case["pre"],after=fresh,unchanged=comparison,
        needsReview=[r for r,x in fresh["rows"].items() if x["state"]!="match"],audit={})
    if mode!="none" and "C" in case["mapping"]:
        ticket=case["mapping"]["C"]
        raw=(work/ticket).read_bytes()
        check(chain.inspection(state)[0]==raw and sha(raw)==case["requests"][ticket],"review projection drift")
        check(pair(source)==original,"source drift")
        folder=output/"reviews"
        votes=cloud(raw,folder) if mode=="gpt" else collect({"candidate":dict(raw=raw)},folder,True)["candidate"]
        check(read(work/"upgraded")==state,"copy drift during review")
        for key in ("first","second"):
            item=votes[key]
            ok,why,notes=assess(data,state,branch,item["answer"],scan.census(state,case["estimates"]))
            report["audit"][key]=dict(confirmed=ok,denials=why,notes=notes,labels=item["labels"])
        x,y=votes["first"]["labels"],votes["second"]["labels"]
        report["audit"]["changed"]=sorted(r for r in x if x[r]!=y[r]) if x and y else None
    check(pair(source)==original,"source changed")
    save(output/"manual.json",report)
    return report


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    cli.add_argument("source",type=Path)
    cli.add_argument("output",type=Path)
    cli.add_argument("--mode",choices=["none","local","gpt"],default="none",
                     help="gpt authorizes two billable projected circuit reviews")
    cli.add_argument("--procurement",type=Path)
    cli.add_argument("--board")
    print(json.dumps(inspect(**vars(cli.parse_args())),ensure_ascii=False,indent=2))
