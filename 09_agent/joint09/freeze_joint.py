"""Freeze disjoint boards, paired protocol, exact code and model before inference."""
from collections import Counter
from pathlib import Path
import hashlib
import sys

from trial_joint import (HERE, LOCK, VERSION, sha, canonical, manifest, legacy, read, require, sources)
from cases_joint import cases, encode, shape
from freeze_steps import history
from score_joint import FAULTS, new_grade
from joint import review, link, prompt
from batch import signature


def previous(archive):
    past,blocked=history(archive)
    older=HERE.parent/"steps09"
    store=archive/"steps09/private"
    seal=read(store/"seal.json")
    require(sha(store/"seal.json")==read(older/"paired.json")["seal"] and
            seal["freeze"]==sha(older/"freeze.json") and
            seal["files"]==manifest(store/"measured"),"old archive")
    for k,meta in read(older/"freeze.json")["boards"].items():
        path=older/"boards"/(k+".json")
        require(sha(path)==meta["hash"],"old input")
        past.append(read(path))
        for arm in meta["order"]:
            run=read(store/"measured"/k/arm/"review.json")
            blocked.update(canonical(r["request"]) for r in run["requests"])
    require(len(past)==60 and len(blocked)==825,"incomplete history")
    return past,blocked


def freeze(archive):
    past,blocked=previous(archive)
    seen={signature(x) for x in past}
    coarse={shape(x) for x in past}
    keys,raw,boards={},{},{}
    counts,defects=Counter(),Counter()
    for i,(name,(b,labels)) in enumerate(cases().items()):
        sig,graph=signature(b),shape(b)
        require(sig not in seen and graph not in coarse,"topology collision "+name)
        seen.add(sig)
        coarse.add(graph)
        data=raw[name]=encode(b)
        boards[name]=dict(hash=hashlib.sha256(data).hexdigest(),graph=graph,
                          order=["joint","old"] if i%2 else ["old","joint"])
        keys[name]=labels
        items=review(data)["items"]
        require(len(items)==len(labels)==6,"scope")
        for x in labels:
            item,=[r for r in items if r["net"]==x["net"]]
            counts[x["family"]]+=1
            if x["verdict"] in FAULTS:
                defects[x["verdict"]]+=1
            if x["task"]=="signal":
                rows=item["devices"]
                require(not item["reason"],"missing signal evidence")
                src,=[r["id"] for r in rows if r["at"]==x["driver"]]
                check=link(rows,src)
                require(check["verdict"]==x["verdict"] and sorted(check["exposed"])==x["exposed"]
                        and sorted(check["receivers"])==x["receivers"],"link mismatch")
                for flag in (True,False):
                    require(canonical(prompt(x["net"],rows,flag)) not in blocked,"prior prompt")
            else:
                require(new_grade(x,item,"rule")["correct"] and
                        item["rule"]["count"]==x["count"],"electrical mismatch")
    require(len(boards)==12 and sum(counts.values())==72,"unexpected batch")
    store=archive/"joint09/private"
    require(not store.exists() and not LOCK.exists(),"existing trial")
    store.mkdir(parents=True)
    (HERE/"boards").mkdir()
    for name,data in raw.items():
        (HERE/"boards"/(name+".json")).write_bytes(data)
    (store/"prior.json").write_bytes(encode(sorted(blocked)))
    (HERE/"key.json").write_bytes(encode(keys))
    config=dict(version=VERSION,code=sources(),key=sha(HERE/"key.json"),boards=boards,
        previousInputs=len(past),previousRequests=len(blocked),prior=sha(store/"prior.json"),
        tasks=dict(counts),defects=dict(defects),model=legacy.EXPECTED_MODEL,digest=legacy.EXPECTED_DIGEST,
        options=legacy.OPTIONS,think=False,retries=0,timeout=legacy.TIMEOUT,budget=dict(old=18,joint=6),
        protocol="One paired pass, alternating arm order. Same 72 nets. No repair. Rule-only, first semantic model answer and joint scores separate. At most one voltage-blind direction recheck.",
        metric="Strict correct net verdict and location. Bus count required. Old signal gets one valid anchor and SAME_DOMAIN counts as negative even on reverse links. Joint requires driver, receivers and exposed set. Model requires source and risk. Missing/pending fails. Recall requires correct alert, old confirmed only. Paired whole-board bootstrap 10000 seed 42.")
    LOCK.write_bytes(encode(config))
    print(sha(LOCK),counts,defects)


if __name__=="__main__":
    freeze(Path(sys.argv[1]))
