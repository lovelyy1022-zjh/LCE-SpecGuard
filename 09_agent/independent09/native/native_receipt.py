"""Offline independent comparison. Reveal answers only for completed attempts."""
import argparse
import json
import re

from native_batch import (OUT,HERE,native,need,load,sha,atomic,upstream,
                          directory,manifest,fixture,pair_samples,pair_verify)
from blind_scan import propose,verify_repair,seal
from pair_base import read_copy
from loop_gate import checks,same_readback,stable,project
from pair_policy import inspect,location
from dual_grade import same_fault


def freeze():
    files=[HERE/f for f in ("native_worker.py","native_batch.py","blind_scan.py",
                            "choose_nodes.py","sources.json")]
    files+=list((HERE.parents[1]/"intentpair09"/"native").glob("pair_*.py"))
    files.append(HERE.parents[1]/"loop09"/"native"/"loop_gate.py")
    return dict(files={p.relative_to(native.ROOT).as_posix():
                       sha(p.read_bytes().replace(b"\r\n",b"\n")) for p in files},
                cases=["fresh1","fresh3","fresh4"],probe="fresh1",seed="source SHA-256")


def thaw():
    old=load(OUT/"lock.json")
    need(old==freeze(),"source or cohort changed")
    return old


def commit_for_replay():
    need(not (OUT/"lock.json").exists(),"locked")
    atomic(OUT,"lock",freeze())


def policy_attempt(state,observed,ops):
    try:
        return verify_repair(state,observed,ops)
    except ValueError:
        return False


def recompute(key,prefix="b1"):
    lock=thaw()
    need(key in lock["cases"],"unselected sample")
    job=directory(prefix+"_"+key)
    result=load(job/"result.json")
    probe=key==lock["probe"]
    need(not result["release"] and result["attempts"]==1+int(probe),"unexpected attempts")
    original=load(job/"injection.json")
    before=original["original"]
    same_readback(load(directory("qual_"+key)/"read.json")["state"],before)
    need(sha(upstream(key))==manifest()[key]["sha256"],"source drift")
    with fixture(key):
        changes=pair_samples.defects(key)
    targets=[dict(ref=a["ref"],pin=a["pin"],old=a["new"],new=a["old"]) for a in changes]
    need(len({location(a) for a in targets})==len(targets)==3,"wrong injection count")
    expected=before
    for a in changes:
        expected=project(expected,a,True)
    stable(expected,original["missing"])
    control=inspect(before)
    baseline=propose(before)["ops"]
    origin=load(job/"blind.json")
    data=read_copy(job,origin)
    head=seal(origin)
    steps=[]
    for i in range(1,result["attempts"]+1):
        base=job/f"retry{i}"
        bound=load(base/"bound.json")
        record=load(base/"write.json")
        state=record["snapshot"]
        ops=bound["request"]["ops"]
        check=dict(request=propose(state),input=seal(state),source=sha(data),parent=head)
        need(bound==check and record["bound"]==seal(bound),"invalid proposal or chain")
        read_copy(base,record["handle"])
        same_readback(original["missing"],state)
        actual=record["mutation"]
        same_readback(state,actual["before"])
        cold=load(base/"cold.json")
        observed=cold["state"]
        read_copy(base,cold["handle"])
        same_readback(actual["after"],observed)
        omitted=bool(probe and i==1)
        applied=ops[:-1] if omitted else ops
        residual=pair_verify.independently_match(before,observed,changes,applied,[])
        passed=policy_attempt(state,observed,ops)
        outcome=dict(accepted=passed,source=head,request=seal(bound),
                     cold=seal(observed),write=seal(actual),omission=omitted)
        need(load(base/"outcome.json")==outcome,"outcome mismatch")
        head=seal(outcome)
        if omitted:
            need(not passed and residual==1,"incomplete write was accepted")
        steps.append(dict(writes=len(applied),cold=list(checks(observed)),
                          residual=residual,vetoed=not passed,rollback=omitted))
    need(result["tip"]==head,"foreign receipt")
    if residual==0:
        same_fault(before,observed)
    return dict(source=key,devices=len(before["pcb"]["components"]),
                pads=len(before["pcb"]["pads"]),sheets=original["sheets"],
                linked=control["linked"],controlProposals=len(baseline),
                held=sum(map(len,control["held"])),objections=len(control["objections"]),
                baseline=list(checks(before)),damaged=list(checks(state)),sites=len(changes),
                exact=sum(a in targets for a in ops),extra=sum(a not in targets for a in ops),
                attempts=steps,complete=not residual and passed,unselectedStable=True,
                stepsSHA256=head,release=False)


def validate(receipt):
    checks_list=receipt["cases"]
    lock=freeze()
    need(receipt["release"] is False and receipt["lock"]==lock,"missing lock")
    need([item["source"] for item in checks_list]==lock["cases"],"cohort drift")
    for row in checks_list:
        need(row["release"] is False and re.fullmatch("[0-9a-f]{64}",row["stepsSHA256"]),
             "unbound track")
        need(row["unselectedStable"] and row["sites"]==3 and row["extra"]==0
             and row["exact"]==row["sites"],"invalid projection")
        need(row["devices"]>0 and row["pads"]>=row["linked"]>=3,"bad coverage")
        probe=row["source"]==lock["probe"]
        steps=row["attempts"]
        need(len(steps)==1+int(probe),"bad attempts")
        for i,stage in enumerate(steps):
            need(stage["rollback"]==bool(i==0 and probe) and
                 stage["writes"]+stage["residual"]==row["sites"],"missing edit or residual")
            if stage["rollback"]:
                need(stage["vetoed"] and stage["residual"]==1,"no rollback evidence")
        final=steps[-1]
        need((not final["vetoed"] and final["residual"]==0)==row["complete"],"acceptance drift")
        if row["complete"]:
            need(final["cold"]==row["baseline"],"design rules changed")
    return True


def report(prefix):
    lock=thaw()
    jobs=[directory(prefix+"_"+key) for key in lock["cases"]]
    need(all((j/"result.json").exists() for j in jobs),"incomplete trial")
    receipt=dict(release=False,lock=lock,cases=[recompute(k,prefix) for k in lock["cases"]])
    validate(receipt)
    return receipt


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("mode",choices=("freeze","grade","verify"))
    p.add_argument("--prefix",default="b1")
    opts=p.parse_args()
    native.OUT=OUT
    if opts.mode=="freeze":
        commit_for_replay()
    else:
        receipt=report(opts.prefix)
        if opts.mode=="grade":
            print(json.dumps(receipt,indent=2))
        else:
            need(json.loads((HERE/"summary.json").read_bytes())==receipt,"public totals changed")
            print("validated native copies, proposals, reopens, rollback and untouched objects")
