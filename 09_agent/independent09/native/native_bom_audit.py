"""Report the raw, rejected BOM transaction separately from post-trial cold results."""
import argparse
import json

from native_bom_trial import (OUT,native,KEY,PATH,HERE,lock,INJECT,read_copy,load,need,sha,
                              upstream,seal,same_fault,checks,expected,suggest,directory)
from dual_grade import tagged
from loop_gate import stable


def report():
    native.OUT=OUT
    job=directory("assembly1")
    need(not (job/"result.json").exists() and load(job/"lock.json")==lock(),
         "not the stopped BOM transaction")
    need(sha(upstream(KEY))==lock()["source"],"source drift")
    trial=load(job/"injection.json")
    mutation=load(job/"mutation.json")
    plan=load(job/"plan.json")
    after=directory("forensicBOM")
    proof=load(after/"verification.json")
    need(not proof["accepted"] and not proof["release"] and
         proof["candidate"]==mutation["handle"],"altered copy")
    read_copy(job,trial["handle"])
    read_copy(job,mutation["handle"])
    read_copy(after,proof["handle"])
    base=trial["state"]["before"]
    damaged=plan["state"]
    final=proof["snapshot"]
    need(not suggest(base)["ops"],"control proposed a change")
    stable(expected(base,INJECT),damaged)
    proposal=suggest(damaged)
    need(proposal==plan["prediction"],"changed proposal")
    ops=proposal["ops"]
    wanted=[dict(ref=x["ref"],old=x["new"],new=x["old"]) for x in INJECT]
    need(len(ops)==len(wanted) and all(x in ops for x in wanted),"wrong repair")
    pre=mutation["state"]["before"]
    post=mutation["state"]["after"]
    identity=lambda s:tagged(s["attrs"],"U8")["uniqueId"]
    need(identity(pre)!=identity(damaged),"no evidence for refusal")
    stable(expected(pre,ops),post)
    remaining=suggest(final)
    restored=sum(tagged(final["attrs"],x["ref"])["value"]==x["new"] for x in ops)
    stableObjects=False
    equivalent=False
    try:
        stable(base,final)
        stableObjects=True
        same_fault(base,final)
        equivalent=not remaining["ops"]
    except ValueError:
        pass
    return dict(lock=lock(),source=KEY,path=PATH,covered=proposal["covered"],
                devices=proposal["devices"],sites=len(INJECT),exact=len(ops),
                changes=INJECT,complete=False,release=False,strictTrace=False,
                discrepancy="U8 uniqueId changed on second in-session read",
                checks=[list(checks(s)) for s in [base,damaged,final]],
                unselectedStable=stableObjects,independentlyColdVerified=equivalent,
                residual=len(remaining["ops"]),restored=restored,
                closingSHA256=seal([mutation,proof]))


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    receipt=report()
    if args.verify:
        need(receipt==json.loads((HERE/"bom_summary.json").read_bytes()),"BOM drift")
        print("verified BOM inference, rejected writes and post-trial cold state")
    else:
        print(json.dumps(receipt,indent=2))
