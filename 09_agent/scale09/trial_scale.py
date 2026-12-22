"""Freeze before polling the loopback-only server. No labels opened by measure."""
import sys
from pathlib import Path
import shutil
import time

from catalog_scale import (HERE, sha, canonical, manifest, require, read, save, shape, signature,
                           documents, encode)
from scale import api, check, request, electrical, MODELS, OPTIONS
from trial_manual import sources, private_inputs
from freeze_manual import history

LOCK = HERE/"freeze.json"
BASE = HERE.parents[1]
PREV = HERE.parent/"manual09"
WARM = dict(messages=[dict(role="user",content="Reply OK")],stream=False,think=False,options=OPTIONS)


def code():
    files = ["trial_scale.py","score_scale.py","cases_scale.py","scale.py","catalog_scale.py"]
    return dict(sources(), **{(HERE/f).relative_to(BASE).as_posix():sha(HERE/f) for f in files})


def previous(archive):
    old, blocked = history(archive)
    store = archive/"manual09/private"
    seal = read(store/"seal.json")
    require(sha(store/"seal.json")==read(PREV/"paired.json")["seal"] and
            sha(PREV/"freeze.json")==seal["freeze"] and manifest(store/"measured")==seal["files"],
            "previous seal")
    for k,meta in read(PREV/"freeze.json")["boards"].items():
        f = PREV/"boards"/(k+".json")
        require(sha(f)==meta["hash"],"previous data")
        old.append(read(f))
    for f in (store/"measured").glob("*/*/review.json"):
        blocked.update(canonical(r["request"]) for r in read(f)["requests"])
    require(len(old)==84 and len(blocked)==1159,"incomplete history")
    return old,blocked


def freeze(store):
    from cases_scale import cases
    require(not LOCK.exists() and not (store/"measured").exists(),"already used")
    archive = store.parents[1]
    prior = archive/"manual09/private"
    past,blocked = previous(archive)
    copies = private_inputs(prior)
    require(sha(prior/"copies.json")==read(PREV/"freeze.json")["copies"] and
            copies==read(prior/"copies.json"),"copy drift")
    for key in read(PREV/"freeze.json")["manuals"]:
        from catalog09 import DOCS
        name = DOCS[key]["file"]+".pdf"
        if not (store/"docs"/name).exists():
            shutil.copyfile(prior/"manuals"/name,store/"docs"/name)
    docs = documents(store/"docs")
    known = {signature(b) for b in past}
    seen = {shape(b) for b in past}
    tasks, labels, requests = {}, {}, set()
    boards = cases()
    for k,(b,c,y) in boards.items():
        sig,graph = signature(b),shape(b)
        digest = canonical(request(b,c))
        require(sig not in known and graph not in seen and digest not in blocked|requests,"repetition")
        known.add(sig)
        seen.add(graph)
        requests.add(digest)
        require(len(y["rules"])==4 and y["rules"]==electrical(b),"rule control mismatch")
        tasks[k] = dict(graph=graph,requestHash=digest)
        labels[k] = y
    (HERE/"boards").mkdir()
    for k,(b,c,_) in boards.items():
        for name,obj in [("board",b),("condition",c)]:
            p = HERE/"boards"/(k+"."+name+".json")
            p.write_bytes(encode(obj))
            tasks[k][name] = sha(p)
    (HERE/"key.json").write_bytes(encode(labels))
    save(store/"past.json",sorted(blocked))
    lock = dict(version="scale09.1",code=code(),boards=tasks,key=sha(HERE/"key.json"),
        manuals=docs,priorBoards=len(past),priorRequests=len(blocked),prior=sha(store/"past.json"),
        copies=sha(prior/"copies.json"),order=list(MODELS),models=MODELS,options=OPTIONS,
        callsPerArm=16,retries=0,think=False,timeoutSeconds=180,
        protocol="One warmed block per model. Identical order and request except tag. No project copies in model score.",
        metric="Exact state on 48 tasks. Recall on 24 target mismatches requires exact state. Unknown fails. Also show 64 deterministic controls separately and combined. Board bootstrap 10000 seed 42.")
    LOCK.write_bytes(encode(lock))
    print(sha(LOCK))


def inputs(k,meta):
    result = []
    for name in ("board","condition"):
        p = HERE/"boards"/(k+"."+name+".json")
        require(sha(p)==meta[name],"input drift")
        result.append(read(p))
    return result


def validate(store, stamp):
    require(sha(LOCK)==stamp,"wrong lock")
    lock = read(LOCK)
    require(code()==lock["code"] and MODELS==lock["models"] and OPTIONS==lock["options"],"source drift")
    require(documents(store/"docs")==lock["manuals"] and sha(store/"past.json")==lock["prior"],"input drift")
    seen = set(read(store/"past.json"))
    for k,meta in lock["boards"].items():
        digest = canonical(request(*inputs(k,meta)))
        require(digest==meta["requestHash"] and digest not in seen,"request drift")
        seen.add(digest)
    return lock


def measure(store, stamp):
    lock = validate(store,stamp)
    out = store/"measured"
    require(not (store/"seal.json").exists(),"sealed")
    out.mkdir()
    save(out/"version.json",api("version"))
    for arm,model in enumerate(lock["order"]):
        folder = out/str(arm)
        folder.mkdir()
        save(folder/"identity.json",dict(model=model,digest=check(model)))
        try:
            warm = api("chat",dict(model=model,**WARM))
            require(warm["done"] and warm["model"]==model,"warmup failed")
            save(folder/"warm.json",warm)
            for k,meta in lock["boards"].items():
                req = request(*inputs(k,meta))
                require(canonical(req)==meta["requestHash"],"prompt drift")
                t = time.monotonic()
                try:
                    reply = api("chat",dict(model=model,**req))
                except Exception as exc:
                    reply = dict(error=type(exc).__name__)
                elapsed = time.monotonic()-t
                save(folder/(k+".json"),dict(request=req,reply=reply,elapsed=elapsed))
                print(model,k,round(elapsed,2),reply.get("done_reason","failed"),flush=True)
            check(model)
        finally:
            api("generate",dict(model=model,keep_alive=0))
    validate(store,stamp)
    save(store/"seal.json",dict(freeze=stamp,files=manifest(out)))
    print("seal",sha(store/"seal.json"))


if __name__=="__main__":
    if sys.argv[1]=="freeze":
        freeze(Path(sys.argv[2]))
    elif sys.argv[1]=="measure":
        measure(Path(sys.argv[2]),sys.argv[3])
