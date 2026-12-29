"""Retrospective paired check on the 36 archived projections. Not part of the new holdout."""
import argparse
from pathlib import Path
from collections import Counter
from batch_run import baseline,checked,read,gate,scan,objection
from batch_inputs import b,save,check,sha,obj
from compact_review import archive,collect,previous
from publish_local_review import answers
from resume_history import resume
from grade_new import verdict
import chain


def decision(source,folder,k,old,new):
    parent=source/"loops"/k
    case=obj(parent/"case.json")
    state=read(parent/"current")
    ticket=case["mapping"]["C"]
    check(chain.inspection(state)[0]==(parent/ticket).read_bytes(),"reviewed state drift")
    data=checked(source,k)
    independent=scan.census(state,case["estimates"])
    check(case["exit"]==independent,"scan drift")
    actions={}
    for name,reply in [("original",old),("updated",new),("arbitrated",new)]:
        if name=="arbitrated":
            ok,reasons,notes=objection.resolve(data,state,case["C"],reply,independent)
        else:
            view=dict(A=case["C"],original=case["A"])
            ok,reasons,notes=baseline(data,state,parent,view,reply,independent)
        if name=="original":
            check(ok==obj(source/"loop-verdicts"/(k+".json"))["C"]["accepted"],"original vote drift")
        if ok:
            dest=folder/k/name
            dest.parent.mkdir(parents=True,exist_ok=True)
            if not dest.exists():
                gate.snapshot(dest,state)
            check(read(dest)==state,"new release changed")
        actions[name]=dict(written=ok,reasons=reasons,notes=notes)
    return actions


def run(source,work,paid=False):
    records=archive(source)
    folder=work/("gpt-history" if paid else "paired-history")
    folder.mkdir(exist_ok=True)
    original,_=answers(source)
    if paid:
        votes=resume(source,work)
        check(set(votes)==set(records),"incomplete GPT audit")
    else:
        votes=collect(records,work/"compact-history",False)
    rows={}
    tokens={}
    for t,e in sorted(records.items()):
        historic=obj(source/"local-audit"/(t+".json"))["reply"]
        answer=votes[t]["answer"]
        orig=original[e["keys"][0][0]][e["keys"][0][1]]["answer"]
        try:
            usable=chain.valid(answer) and type(answer.get("uncertain"))==bool
        except (AttributeError,KeyError,TypeError):
            usable=False
        if not usable:
            answer=None
        tokens[t]=dict(oldValid=bool(orig),valid=bool(usable),oldOutput=historic["eval_count"],
                       output=votes[t]["usage"]["completion"] if paid else votes[t]["output"],
                       oldStop=historic["done_reason"],cases=len(e["keys"]))
        for k,name in e["keys"]:
            case=obj(source/"loops"/k/"case.json")
            if case["mapping"].get("C")==name:
                check(k not in rows,"duplicate")
                rows[k]=decision(source,folder,k,original[k][name]["answer"],answer)
    lock=folder/"decisions.json"
    if not lock.exists():
        save(lock,rows)
    check(obj(lock)==rows,"history decision drift")
    previous.confirm(source)
    manifest=source/"truth"/"manifest.json"
    check(sha(manifest.read_bytes())==obj(source/"freeze.json")["seal"],"label drift")
    labels=obj(manifest)
    originals={}
    for k,actions in rows.items():
        case=labels["cases"][k]
        origin=case["origin"]
        if origin not in originals:
            originals[origin]=b._seal_read(source/"truth"/"originals"/origin,labels["originals"][origin])
        gold=originals[origin]
        view=b._view(b._parse(gold))[0]
        outcome=verdict(source/"loops"/k/"current",gold,view,case["sites"],True)
        for n,row in actions.items():
            if row["written"]:
                check(verdict(folder/k/n,gold,view,case["sites"],True)==outcome,"released mismatch")
        actions.update(group=case["group"],kind=case["kind"],correct=bool(case["sites"] and outcome["ok"]))
    result=dict(tokens=tokens,rows=rows,lock=sha(lock.read_bytes()),paid=paid)
    if paid:
        result["cost"]=previous.sol.cost([x["usage"] for x in votes.values()])
    path=folder/"replay.json"
    if not path.exists():
        save(path,result)
    check(obj(path)==result,"replay changed")
    for n in ("original","updated","arbitrated"):
        print(n,Counter((v["group"],v["correct"],v[n]["written"]) for v in rows.values()))
    print("usable",sum(x["valid"] for x in tokens.values()),len(tokens))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("work",type=Path)
    parser.add_argument("--paid-receipts",action="store_true")
    args=parser.parse_args()
    run(args.archive,args.work,args.paid_receipts)
