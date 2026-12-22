"""Freeze a disjoint set, then run old release, graph and local probes without opening labels."""
import json
from pathlib import Path
import sys
import time
from logic_graph import (HERE, NOT, TIMER, TP, BME, identify, require, read, audit, documents)
from catalog_scale import sha, canonical, manifest, encode, save, signature, shape
from trial_scale import BASE, WARM, previous, code as legacy_sources
from scale import MODELS, OPTIONS, check, api
from split_scale import WORDS
from manual import legacy
from review_scale import analyze
from copy_scale import bus_review

LOCK = HERE/"freeze.json"
OLD = HERE.parent/"scale09"


def sources():
    refs = legacy_sources()
    for file in [OLD/n for n in ("review_scale.py","split_scale.py","copy_scale.py")]+[
            HERE/n for n in ("logic_graph.py","pairs_graph.py","trial_graph.py","score_graph.py")]:
        refs[file.relative_to(BASE).as_posix()] = sha(file)
    return refs


def history(archive):
    boards,seen = previous(archive)
    store = archive/"scale09/private"
    for path,seal,report in [("measured","seal.json","paired.json"),
                             ("diagnostic","diagnostic-seal.json","diagnostic.json")]:
        require(sha(store/seal)==read(OLD/report)["seal"] and
                manifest(store/path)==read(store/seal)["files"],"historical transcript")
        for f in (store/path/"0").glob("s*.json"):
            seen.add(canonical(read(f)["request"]))
    for k,meta in read(OLD/"freeze.json")["boards"].items():
        f = OLD/"boards"/(k+".board.json")
        require(sha(f)==meta["board"],"prior board")
        boards.append(read(f))
    require(len(boards)==100 and len(seen)==1223,"history count")
    return boards,seen


def question(b,c):
    # Extract raw gates from the pins without consulting inferred states or graph paths.
    task = c["task"]
    parts = {p["designator"]:p for p in b["components"]}
    gates = []
    for part in parts.values():
        if identify(part) not in NOT:
            continue
        wires = {x["pinName"]:x["net"] for x in part["pins"]}
        for k in "123456":
            if wires[k+"Y"]:
                gates.append(f"{part['designator']}的{k}A接{wires[k+'A']}，{k}Y接{wires[k+'Y']}")
    ref = c["ref"]
    device = parts[ref]
    p = {x["pinName"]:x["net"] for x in device["pins"]}
    if task=="out":
        sample = c["samples"][ref]
        msg = (f"TLC555的RESET接{p['RESET']}，低电平复位强制输出低，否则TRIG低于CONT的一半则输出高，"
               f"THRES高于CONT则输出低。TRIG和THRES均为{sample['node_mV']}mV，"
               f"CONT为{sample['control_mV']}mV。求OUT电平。")
    elif task=="ce":
        msg = f"TP4056的CE接{p['CE']}。CE高时允许充电，低时禁止充电。根据CE求充电使能。"
    else:
        msg = f"BME280处于I2C模式，SDO接{p['SDO']}。SDO低时地址0x76，高时0x77。求七位地址。"
    prompt = ("求稳态。GND为低，3V3和5V为高。同名线等电位。每个反相器的Y是对应A的相反电平。"
              +"。".join(gates)+f"。{ref} "+msg+"用JSON字段answer回答，取值为"+
              "、".join(WORDS[task])+"，仅在无法确定时选未知。")
    return dict(messages=[dict(role="user",content=prompt)],format=legacy.schema(answer=WORDS[task]),
                stream=False,think=False,options=OPTIONS,keep_alive="5m")


def materialize(folder,pilot=False):
    from pairs_graph import generate
    folder.mkdir()
    keys = {}
    for key,(b,c,y) in generate(pilot).items():
        (folder/(key+".json")).write_bytes(encode(dict(board=b,scenario=c)))
        keys[key] = y
    return keys


def load_case(folder,k):
    data = read(folder/(k+".json"))
    return data["board"],data["scenario"]


def freeze(store):
    from pairs_graph import generate
    require(not LOCK.exists() and not (store/"measured").exists(),"already registered")
    archive = store.parents[1]
    past,blocked = history(archive)
    pilot = list(generate(True).values())
    old = past+[b for b,c,y in pilot]
    graphs = {shape(b) for b in old}
    sigs = {signature(b) for b in old}
    seen = blocked|{canonical(question(b,c)) for b,c,_ in pilot}
    folder = store/"inputs"
    keys = materialize(folder)
    meta = {}
    for k in keys:
        b,c = load_case(folder,k)
        graph,sig,req = shape(b),signature(b),canonical(question(b,c))
        require(graph not in graphs and sig not in sigs and req not in seen,"repetition "+k)
        graphs.add(graph)
        sigs.add(sig)
        seen.add(req)
        meta[k] = dict(shape=graph,signature=sig,requestHash=req)
    save(store/"labels.json",keys)
    lock = dict(code=sources(),inputs=manifest(folder),labels=canonical(keys),cases=meta,
        oldBoards=len(past),oldRequests=len(blocked),development=len(pilot),
        originals=documents(archive/"scale09/private/docs"),models=MODELS,order=list(MODELS),
        controls=4,options=OPTIONS,think=False,callsPerModel=48,retries=0,
        protocol="24 unseen one-pin pairs. Exact previous release vs static graph. Unsupported is pending. Also two independent local model probes per circuit, never used as electrical evidence.",
        metric="One target per circuit, plus four unchanged electrical checks scored separately and combined. Exact states only. Pending fails. Recall requires correct state violating the target. Flip success requires both sides correct. Resample pairs 10000 times seed 42.")
    LOCK.write_bytes(encode(lock))
    print(sha(LOCK))


def validate(store,stamp):
    require(sha(LOCK)==stamp,"wrong freeze")
    lock = read(LOCK)
    require(lock["code"]==sources() and lock["inputs"]==manifest(store/"inputs"),"code/input drift")
    require(lock["originals"]==documents(store.parents[1]/"scale09/private/docs"),"document drift")
    require(lock["models"]==MODELS and lock["options"]==OPTIONS,"model drift")
    return lock


def old_result(b,c):
    try:
        old = analyze(b,c["samples"])
        return dict(state=old["derived"][c["task"]],rules=old["rules"])
    except ValueError as exc:
        # The legacy combined projection rejects unsupported devices. Retain standalone rules.
        return dict(state="unknown",reason=str(exc),rules=bus_review(b))


def measure(store,stamp):
    lock = validate(store,stamp)
    out = store/"measured"
    out.mkdir()
    save(out/"runtime.json",api("version"))
    jobs = {}
    for k,meta in lock["cases"].items():
        board,c = load_case(store/"inputs",k)
        req = question(board,c)
        require(canonical(req)==meta["requestHash"],"prompt drift")
        jobs[k] = req
        save(out/(k+".json"),dict(old=old_result(board,c),graph=audit(board,c["samples"])))
    for i,model in enumerate(lock["order"]):
        folder = out/str(i)
        folder.mkdir()
        save(folder/"identity.json",dict(model=model,digest=check(model)))
        try:
            warm = api("chat",dict(model=model,**WARM))
            require(warm["done"] and warm["model"]==model,"warmup failure")
            save(folder/"warm.json",warm)
            for k,req in jobs.items():
                t = time.monotonic()
                try:
                    reply = api("chat",dict(model=model,**req))
                except Exception as exc:
                    reply = dict(error=type(exc).__name__)
                elapsed = time.monotonic()-t
                save(folder/(k+".json"),dict(request=req,reply=reply,elapsed=elapsed))
                print(model,k,reply.get("done_reason","failed"),round(elapsed,2),flush=True)
            check(model)
        finally:
            api("generate",dict(model=model,keep_alive=0))
    validate(store,stamp)
    save(store/"seal.json",dict(freeze=stamp,files=manifest(out)))
    print("seal",sha(store/"seal.json"))


if __name__=="__main__":
    path = Path(sys.argv[2])
    if sys.argv[1]=="freeze":
        freeze(path)
    elif sys.argv[1]=="measure":
        measure(path,sys.argv[3])
    elif sys.argv[1]=="examples":
        materialize(path)
        require(manifest(path)==read(LOCK)["inputs"],"fixture drift")
