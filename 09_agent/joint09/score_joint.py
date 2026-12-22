"""Post-seal scoring. Replay and verify both arms before opening the key."""
from pathlib import Path
import sys

from trial_joint import (ARMS, HERE, sha, validate, read, save, require, manifest, canonical, legacy)
from joint import Replay, HIGH, CLEAR, PENDING, report, proto
from agent import render

FAULTS={HIGH,"bad_resistor","missing_decoupling","missing_pullup"}


def old_grade(x,run):
    net=x["net"]
    t,=[t for t in run["tools"] if t["net"]==net]
    a=t.get("final",{})
    v=a.get("verdict")
    finding=any(f["net"]==net and f["confirmed"] and f["evidence"]==a.get("at")
                and f["category"]==legacy.CATEGORIES.get(v) for f in run["findings"])
    if x["task"]=="signal":
        # Older interface reports one anchor, no source. Give SAME_DOMAIN the benefit of
        # the doubt for low-to-high links by treating it as "no high-to-low risk".
        risk={"SAME_DOMAIN":CLEAR,"CROSS_DOMAIN":HIGH}.get(v,PENDING)
        allowed=[x["driver"]]+(x["exposed"] if x["exposed"] else x["receivers"])
        ok=risk==x["verdict"] and a.get("at") in allowed
    else:
        risk={"BYPASS_PRESENT":"pass","compliant:pullup_present":"pass"}.get(v,v)
        count=x["task"]!="bus" or a.get("count")==["0","1","2+"][x["count"]]
        ok=risk==x["verdict"] and a.get("at") in x["allowed"] and count
    return dict(correct=ok,alert=finding,hit=ok and finding and x["verdict"] in FAULTS)


def new_grade(x,item,track):
    a=item.get(track) or {}
    ok=a.get("verdict")==x["verdict"]
    if x["task"]=="signal":
        direction=a.get("driver")==x["driver"]
        if track!="model":
            direction=(direction and sorted(a.get("receivers",[]))==x["receivers"] and
                       sorted(a.get("exposed",[]))==x["exposed"])
        ok=ok and direction
    else:
        ok=ok and a.get("at") in x["allowed"] and (x["task"]!="bus" or a.get("count")==x["count"])
    alert=a.get("verdict") in FAULTS
    return dict(correct=ok,alert=alert,hit=ok and alert,pending=a.get("verdict")==PENDING)


def paired(x,old,new):
    item,=[v for v in new["items"] if v["net"]==x["net"]]
    result=dict(family=x["family"],fault=x["verdict"] in FAULTS,old=old_grade(x,old),
                rule=new_grade(x,item,"rule"),joint=new_grade(x,item,"final"))
    if x["task"]=="signal":
        result.update(model=new_grade(x,item,"model"),source=item["source"],
                      recheck="recheck" in item,
                      modelDriver=(item.get("model") or {}).get("driver")==x["driver"],
                      jointDriver=item["final"]["driver"]==x["driver"])
    return result


def replay_all(store,stamp):
    require(sha(store/"seal.json")==stamp,"wrong seal")
    seal=read(store/"seal.json")
    lock=validate(seal["freeze"],store)
    dest=store/"measured"
    require(manifest(dest)==seal["files"],"archive drift")
    blocked=set(read(store/"prior.json"))
    runs,timing={},{}
    for k,b in lock["boards"].items():
        raw=(HERE/"boards"/(k+".json")).read_bytes()
        runs[k],timing[k]={},{}
        for arm in b["order"]:
            folder=dest/k/arm
            client=Replay(folder)
            wire=list(client.records)
            run=ARMS[arm][0](raw,client)
            require(not client.invalid and not client.records,"unmatched replies")
            proto.guard(run,read(folder/"review.json"))
            text=(render if arm=="old" else report)(run)
            require(text.encode()==(folder/"report.md").read_bytes(),"report drift")
            require(run["readOnly"] and not run["executed"] and not run.get("proposals"),"write")
            require(len(wire)==len(run["requests"])<=lock["budget"][arm],"budget drift")
            for receipt in wire:
                fingerprint=canonical(receipt["request"])
                require(fingerprint not in blocked,"repeated request")
                blocked.add(fingerprint)
            runs[k][arm]=run
            timing[k][arm]=dict(calls=len(wire),seconds=round(sum(x["seconds"] for x in wire),3),
                                failures=len(run["failures"]))
        offline=ARMS["joint"][0](raw)
        proto.guard([r["rule"] for r in runs[k]["joint"]["items"]],[r["final"] for r in offline["items"]])
    return lock,seal,runs,timing


def evaluate(store,stamp):
    lock,seal,runs,timing=replay_all(store,stamp)
    require(sha(HERE/"key.json")==lock["key"],"key drift")
    keys=read(HERE/"key.json")
    require(keys.keys()==runs.keys(),"board set")
    result=dict(freeze=seal["freeze"],seal=stamp,seconds=round(seal["seconds"],2),
                executed=False,ready=False,boards={})
    for name,labels in keys.items():
        rows=[paired(x,runs[name]["old"],runs[name]["joint"]) for x in labels]
        result["boards"][name]=dict(items=rows,timing=timing[name])
    save(store/"paired.json",result)
    return result


if __name__=="__main__":
    print("verified",len(evaluate(Path(sys.argv[1]),sys.argv[2])["boards"]))
