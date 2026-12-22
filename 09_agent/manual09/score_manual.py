"""Read the key only after verifying the sealed HTTP streams and replaying all arms."""
import sys
import json
from pathlib import Path
from trial_manual import ARMS, REAL, schedule, validate, sha, canonical, manifest, read, require, save, HERE
from manual import HIGH, PENDING, Replay, proto, joint, report, resolve, role_request

FAULTS={HIGH,"bad_resistor","missing_pullup","missing_decoupling"}


def grade(x,decision):
    verdict=decision["verdict"]
    if x["task"]=="signal":
        location=(x["driver"]==decision["driver"] and sorted(decision["receivers"])==x["receivers"]
                  and sorted(decision["exposed"])==x["exposed"])
    else:
        location=decision["at"] in x["allowed"] and (x["task"]!="bus" or decision["count"]==x["count"])
    alert=verdict in FAULTS
    ok=location and verdict==x["verdict"]
    return dict(correct=ok,alert=alert,hit=ok and alert,pending=verdict==PENDING)


def paired(x,runs):
    row=dict(family=x["family"],fault=x["verdict"] in FAULTS)
    for arm in ARMS:
        item,=[r for r in runs[arm]["items"] if r["net"]==x["net"]]
        row[arm]=grade(x,item["final"])
        if arm=="manual":
            row["rule"]=grade(x,item["rule"])
            row["source"]=item["source"]
        if x["task"]!="signal":
            continue
        rows=item["devices"]
        require(len(rows)==1+len(x["receivers"]),"incomplete endpoints")
        row["position"]=[r["at"] for r in rows].index(x["driver"])
        row["size"]=len(rows)
        if arm=="guarded":
            driver=(item["model"] or {}).get("driver")
            row["firstIndex"]=next((i for i,r in enumerate(rows) if r["at"]==driver),None)
            row["rechecked"]="reversedChoice" in item
        else:
            row["driverCorrect"]=item["final"]["driver"]==x["driver"]
            if item["roles"]:
                row["rolesCorrect"]=sum(v==("out" if at==x["driver"] else "in")
                                         for at,v in item["roles"].items())
                rev=list(reversed(rows))
                require(resolve(rev,item["roles"])==item["final"],"order-dependent assignment")
                row["noList"]=all(set(json.loads(
                    role_request(x["net"],r)["messages"][1]["content"]))=={"net","pin"} for r in rev)
    return row


def replay(store,stamp):
    require(sha(store/"seal.json")==stamp,"seal mismatch")
    seal=read(store/"seal.json")
    lock=validate(store,seal["freeze"])
    out=store/"measured"
    require(manifest(out)==seal["files"],"archive drift")
    blocked=set(read(store/"prior.json"))
    records,times={},{}
    for k,arm,path,limit in schedule(lock,store):
        folder=out/k/arm
        client=Replay(folder)
        wire=list(client.records)
        engine=ARMS[arm][0]
        run=engine(path.read_bytes(),client)
        require(not client.invalid and not client.records and len(wire)==len(run["requests"])<=limit,
                "unmatched replies")
        proto.guard(run,read(folder/"review.json"))
        renderer=joint.report if arm=="guarded" else report
        require(renderer(run).encode()==(folder/"report.md").read_bytes(),"report drift")
        require(run["readOnly"] and not run["executed"],"write")
        for r in wire:
            fp=canonical(r["request"])
            require(fp not in blocked,"duplicate")
            blocked.add(fp)
        if arm=="manual":
            offline=engine(path.read_bytes())
            proto.guard([r["rule"] for r in run["items"]],[r["final"] for r in offline["items"]])
        records.setdefault(k,{})[arm]=run
        times.setdefault(k,{})[arm]=dict(calls=len(wire),seconds=round(sum(w["seconds"] for w in wire),3),
                                          failures=len(run["failures"]))
    return lock,seal,records,times


def score(store,stamp):
    lock,seal,records,times=replay(store,stamp)
    require(sha(HERE/"key.json")==lock["key"],"key drift")
    keys=read(HERE/"key.json")
    require(keys.keys()==lock["boards"].keys() and set(records)==set(keys)|set(REAL),"coverage")
    result=dict(freeze=seal["freeze"],seal=stamp,seconds=round(seal["seconds"],2),boards={},
                executed=False,ready=False)
    for name,labels in keys.items():
        result["boards"][name]=dict(items=[paired(x,records[name]) for x in labels],timing=times[name])
    real={}
    for name in REAL:
        r=records[name]["manual"]
        real[name]=dict(timing=times[name],layout=read(store/"copies.json")[name]["layout"],
            filters=[dict(net=p["net"],at=t["at"],state=t["state"]) for p in r["filters"] for t in p["loads"]],
            nets={t["net"]:t["final"]["verdict"] for t in r["items"]},
            timer=[dict(t,correct=t["prediction"]=={"below_half_CONT":"高","above_CONT":"低"}[t["condition"]])
                   for t in r["timers"]])
    save(store/"real.json",real)
    save(store/"paired.json",result)
    print("replayed",len(records),"boards and copies")


if __name__=="__main__":
    score(Path(sys.argv[1]),sys.argv[2])
