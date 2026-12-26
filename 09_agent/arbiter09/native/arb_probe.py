"""Negative controls. Only simulate damage to detached manifest copies. Never edit a checkpoint."""
import argparse
from copy import deepcopy

from arb_fixture import directory,load,need,native_jobs
from arb_journal import anchor,read,seal,atomic
from arb_run import restore
from dual_grade import same_fault


def alter(record,key):
    changed=deepcopy(record)
    if key=="copy":
        changed["copy"]["sha"]="0"*64
    elif key=="parent":
        changed["parent"]="0"*64
    elif key=="snapshot":
        changed["snapshot"]="0"*64
    elif key=="directory":
        changed["directory"]="../invalid"
    elif key=="closed":
        changed["closed"]=False
    else:
        raise ValueError("unknown mutation")
    return changed


def scenarios(job,other):
    mark=load(job/"correct.json")
    foreign=load(other/"correct.json")
    need(job!=other and foreign["job"]!=mark["job"],"same job")
    return dict(foreign=foreign,**{key:alter(mark,key) for key in
                ("copy","parent","snapshot","directory","closed")})


def reject(job,simulated):
    bound,_,_=anchor(job)
    pin=seal(bound)
    genuine,_,_=read(job,"correct",pin)
    need(genuine["job"]==job.name,"unusable source")
    result=[]
    for tag,mark in simulated.items():
        try:
            read(job,"correct",pin,mark)
        except ValueError:
            result.append(tag)
        else:
            raise ValueError("failed to reject "+tag)
    return sorted(result)


def verify(job,other):
    fake=load(job/"challenges.json")
    need(fake==scenarios(job,other),"control drift")
    refused=reject(job,fake)
    record=load(job/"refused.json")
    need(record["rejected"]==refused and record["rollback"]==dict(action="restored",
         reason="manifest mismatch",stable=True,release=False),"gate outcome changed")
    bound,_,state=anchor(job)
    tip=load(job/"outcome.json")["tip"]
    need(tip==record["tip"]==seal(load(job/"final.json")),"accepted branch changed")
    read(job,"final",seal(load(job/"repour.json")))
    marker,observed,_=read(job,"rejection",seal(bound))
    need(marker["source"]==bound["source"],"bad rollback input")
    same_fault(state,observed)
    return dict(rejected=refused,acceptedCopyUnchanged=True,rollbackReopened=True)


def run(job,other):
    bound,source,state=anchor(job)
    tip=load(job/"outcome.json")["tip"]
    need(tip==seal(load(job/"final.json")),"missing validated candidate")
    atomic(job,"challenges",scenarios(job,other))
    refused=reject(job,load(job/"challenges.json"))
    # Test the common recovery path once after the batch of preflight rejections.
    rollback=restore(job,bound,source,state,"manifest mismatch","rejection")
    atomic(job,"refused",dict(rejected=refused,tip=tip,rollback=rollback))
    return verify(job,other)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("accepted")
    p.add_argument("other")
    args=p.parse_args()
    with native_jobs():
        print(run(directory(args.accepted),directory(args.other)))
