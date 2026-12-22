"""Preflight full history and registered copies. No model calls."""
from collections import Counter
from pathlib import Path
import hashlib
import sys

from trial_manual import (HERE,LOCK,VERSION,private_inputs,verify_originals,sources,legacy,read,
                          sha,manifest,canonical,require,review)
from boards09 import cases,encode,shape
from score_manual import FAULTS,grade
from freeze_joint import previous
from batch import signature


def history(archive):
    past,blocked=previous(archive)
    path=HERE.parent/"joint09"
    store=archive/"joint09/private"
    seal=read(store/"seal.json")
    require(sha(store/"seal.json")==read(path/"paired.json")["seal"] and
            sha(path/"freeze.json")==seal["freeze"] and manifest(store/"measured")==seal["files"],
            "historical seal")
    for k,meta in read(path/"freeze.json")["boards"].items():
        f=path/"boards"/(k+".json")
        require(sha(f)==meta["hash"],"previous input drift")
        past.append(read(f))
        for arm in meta["order"]:
            blocked.update(canonical(x["request"]) for x in read(store/"measured"/k/arm/"review.json")["requests"])
    require(len(past)==72 and len(blocked)==1036,"history coverage")
    return past,blocked


def freeze(store):
    past,blocked=history(store.parents[1])
    old={signature(x) for x in past}
    seen={shape(x) for x in past}
    originals=verify_originals(store/"manuals")
    copies=private_inputs(store)
    raw,keys,meta={},{},{}
    positions,tasks,faults=Counter(),Counter(),Counter()
    for i,(name,(board,labels)) in enumerate(cases().items()):
        sig,graph=signature(board),shape(board)
        require(sig not in old and graph not in seen,"duplicate topology "+name)
        old.add(sig)
        seen.add(graph)
        raw[name]=encode(board)
        keys[name]=labels
        meta[name]=dict(hash=hashlib.sha256(raw[name]).hexdigest(),graph=graph,
                        order=["manual","guarded"] if i%2 else ["guarded","manual"])
        r=review(raw[name])
        require(len(labels)==len(r["items"])==7 and not r["failures"],"board scope")
        for x in labels:
            item,=[t for t in r["items"] if t["net"]==x["net"]]
            if x["family"]=="function":
                require(item["reason"]=="needs-model","function bypass")
            else:
                require(grade(x,item["final"])["correct"],"evidence conflict "+name)
            tasks[x["family"]]+=1
            if x["verdict"] in FAULTS:
                faults[x["verdict"]]+=1
            if x["task"]=="signal":
                endpoints=sorted(x["receivers"]+[x["driver"]])
                positions[str(len(endpoints))+"-"+str(endpoints.index(x["driver"]))]+=1
    require(positions=={"2-0":21,"2-1":21,"3-0":2,"3-1":2,"3-2":2},"position imbalance")
    require(len(raw)==12 and not LOCK.exists() and not (store/"measured").exists(),"old trial")
    (HERE/"boards").mkdir()
    for k,v in raw.items():
        (HERE/"boards"/(k+".json")).write_bytes(v)
    (HERE/"key.json").write_bytes(encode(keys))
    (store/"prior.json").write_bytes(encode(sorted(blocked)))
    (store/"copies.json").write_bytes(encode(copies))
    config=dict(version=VERSION,code=sources(),boards=meta,key=sha(HERE/"key.json"),
        previousInputs=len(past),previousRequests=len(blocked),prior=sha(store/"prior.json"),
        copies=sha(store/"copies.json"),manuals=originals,tasks=dict(tasks),defects=dict(faults),
        positions=dict(positions),budget=dict(guarded=8,manual=2,copy=12),
        model=legacy.EXPECTED_MODEL,digest=legacy.EXPECTED_DIGEST,options=legacy.OPTIONS,
        retries=0,think=False,timeout=legacy.TIMEOUT,
        protocol="One paired pass, alternating order. Guarded joint.2 vs datasheet and isolated roles. Three previously seen editor copies separate. Timer conditions: below half control -> high, above control -> low with reset inactive.",
        metric="All 84 networks. Exact driver, receivers, exposed set and risk. Recommended input ceiling for identified inverters. Others use nominal domain comparison. Electrical checks require anchor and verdict, bus also count. Pending fails. Exact defect hits. Board percentile bootstrap 10000 seed 42.")
    LOCK.write_bytes(encode(config))
    print(sha(LOCK),tasks,faults,positions)


if __name__=="__main__":
    freeze(Path(sys.argv[1]))
