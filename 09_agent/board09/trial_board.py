"""Board-level freeze and single-pass local measurements. No fault labels during prediction."""
from pathlib import Path
import sys
import time
from board_scan import HERE, transaction, pack, parse, need, scan
from trial_analog import (MODEL,MODELS,api,check,legacy,decode,WARM,OPTIONS,history,code,
                          canonical,manifest,shape,sha,load,save_file)
from fixtures_analog import snapshot

LOCK = HERE/"freeze.json"


def sources():
    return {**code(),**{"09_agent/board09/"+n:sha(HERE/n) for n in
            ("board_scan.py","fixtures_board.py","trial_board.py","score_board.py")}}


def question(b):
    lines = []
    for ref,x in sorted(b["parts"].items()):
        lines.append(f"{ref} {' '.join(x['nodes'])} {x['value']:.7g} ±{100*x['tol']}%")
    for key,q in sorted(b["checks"].items()):
        lines.append(f"{key} {q['mode']} {q['min']:.6g}~{q['max']:.6g} "+
                     (f"Hz={q['hz']:.6g}" if q["mode"]=="gain" else ""))
    content = ("判断整板有无任一越界。VIN=5V，R欧，C法，volts为直流电压，gain为幅值比，"
        "headroom为节点电压减4.75V，电流负载单位A。考虑容差端点。只回答JSON state合格、故障或未知。\n"+
        "\n".join(lines)+"\nloads="+str(dict(sorted(b["loads"].items()))))
    return dict(messages=[dict(role="user",content=content)],format=legacy.schema(state=["合格","故障","未知"]),
                stream=False,think=False,keep_alive="5m",options=OPTIONS)


def prior(archive):
    boards,blocked = history(archive)
    for group in ("graph09","analog09"):
        store = archive/group/"private"
        ref = HERE.parent/group
        need(sha(store/"seal.json")==load(ref/"paired.json")["seal"] and
             manifest(store/"measured")==load(store/"seal.json")["files"] and
             manifest(store/"inputs")==load(ref/"freeze.json")["inputs"],"history drift")
        for f in (store/"inputs").glob("*.json"):
            raw = load(f)
            if group=="graph09":
                boards.append(raw["board"])
                log = store/"measured"/"0"/f.name
            else:
                boards.append(snapshot(raw))
                log = store/"measured"/f.stem/"run.json"
            blocked.add(canonical(load(log)["request"]))
    need(len(boards)==208 and len(blocked)==1331,"archive coverage")
    return boards,blocked


def create(folder):
    from fixtures_board import cases
    folder.mkdir()
    labels = {}
    for k,(b,y) in cases().items():
        save_file(folder/(k+".json"),b)
        labels[k] = y
    return labels


def freeze(store):
    from fixtures_board import oracle
    boards,blocked = prior(store.parents[1])
    seen = {shape(b) for b in boards}
    need(not LOCK.exists() and not (store/"measured").exists(),"used trial")
    folder = store/"inputs"
    labels = create(folder)
    tasks = {}
    for key,y in labels.items():
        b = load(folder/(key+".json"))
        sig,req = shape(snapshot(b)),canonical(question(b))
        need(sig not in seen and req not in blocked,"repeat "+key)
        need(oracle(b,y)==set(y["faults"].values()),"fault oracle")
        seen.add(sig)
        blocked.add(req)
        tasks[key] = dict(shape=sig,requestHash=req)
    save_file(store/"key.json",labels)
    save_file(LOCK,dict(code=sources(),model=MODEL,digest=MODELS[MODEL],options=OPTIONS,
        calls=30,think=False,retries=0,priorInputs=len(boards),priorRequests=1331,
        tasks=tasks,inputs=manifest(folder),labels=canonical(labels),
        metric="Board pass/fault accuracy, injected branch coverage, and exact part set. Strict end-to-end: "
        "all faulty branches found, exact faulty positions edited, clean independent post-check, no collateral changes. "
        "Functional recovery allows another authorized position. Ten clean, ten single and ten double. "
        "No fault hints. Shared illustrative SKU catalogue. Separate local model only predicts board class."))
    print(sha(LOCK))


def validate(store,stamp):
    need(sha(LOCK)==stamp,"wrong trial")
    cfg = load(LOCK)
    need(cfg["code"]==sources() and cfg["inputs"]==manifest(store/"inputs"),"input drift")
    need(cfg["model"]==MODEL and cfg["digest"]==MODELS[MODEL] and cfg["options"]==OPTIONS,"model drift")
    return cfg


def measure(store,stamp):
    cfg = validate(store,stamp)
    out = store/"measured"
    out.mkdir()
    save_file(out/"runtime.json",dict(digest=check(MODEL),version=api("version")))
    try:
        warm = api("chat",dict(model=MODEL,**WARM))
        need(warm["done"] and warm["model"]==MODEL,"warmup")
        save_file(out/"warm.json",warm)
        for k,meta in cfg["tasks"].items():
            path = store/"inputs"/(k+".json")
            req = question(load(path))
            need(canonical(req)==meta["requestHash"],"request drift")
            transaction(path,out/k)
            t = time.monotonic()
            try:
                reply = api("chat",dict(model=MODEL,**req))
            except Exception as exc:
                reply = dict(error=type(exc).__name__)
            elapsed = time.monotonic()-t
            save_file(out/k/"response.json",dict(request=req,reply=reply,seconds=elapsed))
            print(k,reply.get("done_reason","failed"),round(elapsed,2),flush=True)
        check(MODEL)
    finally:
        api("generate",dict(model=MODEL,keep_alive=0))
    validate(store,stamp)
    save_file(store/"seal.json",dict(freeze=stamp,files=manifest(out)))
    print("seal",sha(store/"seal.json"))


if __name__=="__main__":
    path = Path(sys.argv[2])
    if sys.argv[1]=="freeze":
        freeze(path)
    elif sys.argv[1]=="measure":
        measure(path,sys.argv[3])
    elif sys.argv[1]=="examples":
        create(path)
        need(manifest(path)==load(LOCK)["inputs"],"example drift")
