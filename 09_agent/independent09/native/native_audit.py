"""Report stopped transactions and cold reads independently of first-pass decisions."""
import argparse
import json

from native_receipt import (OUT,HERE,directory,load,read_copy,seal,inspect,need,
                            stable,same_fault,same_readback,thaw,native,fixture,
                            pair_samples,propose,project,policy_attempt,recompute,
                            checks,manifest,upstream,sha,pair_verify)
from dual_grade import tagged


def pinned(key):
    need(sha(upstream(key))==manifest()[key]["sha256"],"changed project")
    job=directory("b1_"+key)
    injection=load(job/"injection.json")
    baseline=injection["original"]
    with fixture(key):
        changes=pair_samples.defects(key)
    expected=baseline
    for op in changes:
        expected=project(expected,op,True)
    missing=injection["missing"]
    actual=load(job/"blind.json")
    origin=read_copy(job,actual)
    stamp=seal(actual)
    decision=load(job/"retry1"/"bound.json")
    need(decision["source"]==sha(origin) and decision["parent"]==stamp,"wrong input")
    need(propose(missing)==decision["request"],"inconsistent scanner")
    ops=decision["request"]["ops"]
    correct=[dict(ref=x["ref"],pin=x["pin"],old=x["new"],new=x["old"]) for x in changes]
    need(len(changes)==len(ops)==3 and all(x in ops for x in correct),"inexact plan")
    clean=inspect(baseline)
    need(not (clean["held"] or clean["ready"] or clean["objections"]),"prior anomaly")
    info=dict(source=key,devices=len(baseline["pcb"]["components"]),
              pads=len(baseline["pcb"]["pads"]),sheets=injection["sheets"],
              linked=clean["linked"],controlProposals=0,held=0,objections=0,
              baseline=list(checks(baseline)),damaged=list(checks(missing)),sites=3,
              exact=3,extra=0,release=False)
    return info,job,baseline,expected,missing,stamp,decision,changes


def first():
    # Recheck from the physical cold reads. Do not silently normalize corrupted text.
    row,job,base,expected,missing,head,initial,changes=pinned("fresh1")
    desc=lambda state:tagged(state["sch"]["components"],"H5")["otherProperty"]["Description"]
    need(desc(base)!=desc(missing) and "\ufffd" in desc(missing),"missing live text discrepancy")
    same_readback(load(directory("qual_fresh1")/"read.json")["state"],base)
    result=load(job/"result.json")
    need(not result["release"] and result["attempts"]==2,"omission control drift")
    steps=[]
    for i in (1,2):
        folder=job/f"retry{i}"
        bound=load(folder/"bound.json")
        write=load(folder/"write.json")
        cold=load(folder/"cold.json")
        state=write["snapshot"]
        need(desc(base)==desc(state)==desc(cold["state"]),"cold text drift")
        stable(expected,state)
        need(bound==dict(initial,parent=head,input=seal(state)) and propose(state)==bound["request"]
             and write["bound"]==seal(bound),"stale request")
        need(checks(state)==checks(missing),"diagnostics changed on reopen")
        read_copy(folder,write["handle"])
        read_copy(folder,cold["handle"])
        edit=write["mutation"]
        same_readback(state,edit["before"])
        same_readback(edit["after"],cold["state"])
        ops=bound["request"]["ops"]
        applied=ops[:-1] if i==1 else ops
        residual=pair_verify.independently_match(base,cold["state"],changes,applied,[])
        ok=policy_attempt(state,cold["state"],ops)
        need(ok==(i==2) and residual==2-i,"incorrect omission control")
        record=dict(accepted=ok,source=head,request=seal(bound),cold=seal(cold["state"]),
                    write=seal(edit),omission=i==1)
        need(load(folder/"outcome.json")==record,"outcome mismatch")
        head=seal(record)
        steps.append(dict(writes=len(applied),cold=list(checks(cold["state"])),
                          residual=residual,vetoed=not ok,rollback=i==1))
    need(result["tip"]==head,"stale final decision")
    same_fault(base,cold["state"])
    return dict(row,attempts=steps,complete=True,unselectedStable=True,stepsSHA256=head,
                strictTrace=False,discrepancy="live injection H5 Description encoding",
                independentlyColdVerified=True)


def last():
    row,job,base,expected,missing,stamp,bound,changes=pinned("fresh4")
    folder=job/"retry1"
    need(not (job/"result.json").exists() and not (folder/"write.json").exists(),
         "not a stopped transaction")
    audit=directory("forensic4")
    proof=load(audit/"verification.json")
    need(not proof["accepted"] and not proof["release"],"forensic release")
    read_copy(folder,proof["candidate"])
    read_copy(audit,proof["handle"])
    observed=proof["snapshot"]
    visible=inspect(observed)
    pending=[a for group in visible["ready"]+visible["held"] for a in group]
    clean=not (pending or visible["objections"])
    equivalent=False
    stableObjects=False
    try:
        stable(base,observed)
        stableObjects=True
        same_fault(base,observed)
        equivalent=clean
    except ValueError:
        pass
    need(tagged(missing["attrs"],"U8")["uniqueId"]!=tagged(base["attrs"],"U8")["uniqueId"],
         "unexplained metadata discrepancy")
    return dict(row,attempts=[dict(writes=None,residual=None,vetoed=True,rollback=False,cold=None)],
                complete=False,unselectedStable=stableObjects,stepsSHA256=seal([bound,proof]),
                strictTrace=False,discrepancy="in-session object attributes changed",
                independentlyColdVerified=equivalent,postMortem=dict(checks=list(checks(observed)),
                    proposals=len(pending),objections=len(visible["objections"]),
                    equivalent=equivalent,released=False))


def report():
    native.OUT=OUT
    rows=[first(),dict(recompute("fresh3"),strictTrace=True,independentlyColdVerified=True),
          last()]
    return dict(release=False,lock=thaw(),cases=rows)


def validate(doc):
    from native_receipt import freeze
    group=freeze()
    need(doc["lock"]==group and not doc["release"],"invalid audit lock")
    rows=doc["cases"]
    need([r["source"] for r in rows]==group["cases"],"cohort mismatch")
    for row in rows:
        need(row["sites"]==row["exact"]==3 and not row["extra"] and not row["release"],
             "wrong contribution")
        if row["complete"]:
            need(row["independentlyColdVerified"] and row["unselectedStable"]
                 and row["attempts"][-1]["cold"]==row["baseline"],"invalid completion")
    omission=rows[0]["attempts"][0]
    need(omission["vetoed"] and omission["rollback"] and omission["residual"]==1,
         "partial group passed")
    need(not rows[-1]["complete"] and not rows[-1]["postMortem"]["released"],
         "stopped case promoted")
    return True


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--verify",action="store_true")
    args=cli.parse_args()
    receipt=report()
    validate(receipt)
    if args.verify:
        need(receipt==json.loads((HERE/"summary.json").read_bytes()),"audit drift")
        print("verified native outcomes, cold reads and stopped transaction")
    else:
        print(json.dumps(receipt,indent=2))
