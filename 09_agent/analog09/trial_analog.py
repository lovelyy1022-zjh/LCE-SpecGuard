"""Register the network cases and protocol before running the local experiment."""
import sys
import time
from pathlib import Path
from analog_net import HERE, need, pack, parse, evaluate, transact

sys.path.insert(0,str(HERE.parent/"graph09"))
from trial_graph import history, sources, manifest, canonical, sha, shape, signature, WARM, api, check
from scale import MODELS, OPTIONS, legacy, decode

LOCK = HERE/"freeze.json"
MODEL = "qwen3:1.7b"


def load(path):
    return parse(path.read_bytes())


def save_file(path,obj):
    with path.open("xb") as f:
        f.write(pack(obj))


def code():
    return {**sources(), **{"09_agent/analog09/"+n:sha(HERE/n) for n in
            ["analog_net.py","fixtures_analog.py","trial_analog.py","score_analog.py"]}}


def question(case):
    # No answer key, editable-component list, repair values or computed quantities.
    wires = [f"{ref} {p['kind']} {p['nodes'][0]} {p['nodes'][1]} {p['value']:.10g} ±{100*p['tol']:.2g}%"
             for ref,p in sorted(case["parts"].items())]
    text = ("判断线性电路是否在标称与所有容差端点均满足范围。R单位欧，C单位法，loads是节点流向地的安培数。"
            "volts是节点直流电压，gain是hz频率下幅值比，headroom是节点电压减regulated减dropout，"
            "watts是电阻功耗。越界答故障，满足答合格，无法判断答未知。JSON字段state。\n"+
            "\n".join(wires)+"\n"+pack({k:case[k] for k in ("rails","loads","checks")}).decode())
    return dict(messages=[dict(role="user",content=text)],format=legacy.schema(state=["合格","故障","未知"]),
                stream=False,think=False,keep_alive="5m",options=OPTIONS)


def create(folder):
    from fixtures_analog import build
    folder.mkdir()
    labels = {}
    for k,(b,y) in build().items():
        save_file(folder/(k+".json"),b)
        labels[k] = y
    return labels


def freeze(store):
    from fixtures_analog import truth,snapshot
    archive = store.parents[1]
    old,blocked = history(archive)
    prev = archive/"graph09/private"
    graph = HERE.parent/"graph09"
    need(sha(prev/"seal.json")==load(graph/"paired.json")["seal"] and
         manifest(prev/"measured")==load(prev/"seal.json")["files"] and
         manifest(prev/"inputs")==load(graph/"freeze.json")["inputs"],"graph history")
    for f in sorted((prev/"inputs").glob("*.json")):
        old.append(load(f)["board"])
        blocked.add(canonical(load(prev/"measured"/"0"/f.name)["request"]))
    need(len(old)==148 and len(blocked)==1271,"history count")
    seen = {shape(x) for x in old}
    prior = {signature(x) for x in old}
    config = dict(priorBoards=len(old),priorPrompts=len(blocked),code=code(),model=MODEL,digest=MODELS[MODEL],
        options=OPTIONS,think=False,calls=60,retries=0,requests={},topologies={},
        protocol="One registered pass on 30 pairs. One changed value. Labels isolated until seal. "
        "Engine and local model separately. Independent closed-form check before and after. "
        "All faults and editable faults both denominators. A refusal is not a repair. "
        "A repair must pass all checks, persist exactly one authorized change and preserve input. "
        "Five locked pairs. No native design edits.")
    need(not LOCK.exists() and not (store/"measured").exists(),"trial exists")
    folder = store/"inputs"
    labels = create(folder)
    for name,y in labels.items():
        case = load(folder/(name+".json"))
        s = snapshot(case)
        fingerprint = shape(s)
        req = canonical(question(case))
        need(req not in blocked and signature(s) not in prior,"historical collision")
        blocked.add(req)
        config["requests"][name] = req
        if name.endswith("a"):
            need(fingerprint not in seen,"duplicate topology")
            seen.add(fingerprint)
            config["topologies"][name[:-1]] = fingerprint
        else:
            a = load(folder/(name[:-1]+"a.json"))
            need(config["topologies"][name[:-1]]==fingerprint and truth(a,y)["state"]!=truth(case,y)["state"],
                 "bad pair")
            diff = [k for k in a["parts"] if a["parts"][k]!=case["parts"][k]]
            need(len(diff)==1,"edit count")
            a["parts"][diff[0]]["value"] = case["parts"][diff[0]]["value"]
            need(a==case,"non-target drift")
    save_file(store/"labels.json",labels)
    config.update(inputs=manifest(folder),labels=canonical(labels))
    save_file(LOCK,config)
    print(sha(LOCK))


def validate(store,stamp):
    need(sha(LOCK)==stamp,"lock mismatch")
    config = load(LOCK)
    need(config["code"]==code() and config["inputs"]==manifest(store/"inputs"),"source or input drift")
    need(config["model"]==MODEL and config["digest"]==MODELS[MODEL] and config["options"]==OPTIONS,"model drift")
    return config


def measure(store,stamp):
    config = validate(store,stamp)
    out = store/"measured"
    out.mkdir()
    save_file(out/"runtime.json",dict(version=api("version"),digest=check(MODEL)))
    try:
        warm = api("chat",dict(model=MODEL,**WARM))
        need(warm["done"] and warm["model"]==MODEL,"warmup")
        save_file(out/"warm.json",warm)
        for name,digest in config["requests"].items():
            source = store/"inputs"/(name+".json")
            case = load(source)
            req = question(case)
            need(canonical(req)==digest,"prompt drift")
            before = evaluate(case)
            action = transact(source,out/name)
            after = evaluate(load(out/name/"copy.json"))
            t = time.monotonic()
            try:
                reply = api("chat",dict(model=MODEL,**req))
            except Exception as exc:
                reply = dict(error=type(exc).__name__)
            elapsed = time.monotonic()-t
            save_file(out/name/"run.json",dict(before=before,after=after,action=action,request=req,
                                              reply=reply,seconds=elapsed))
            print(name,reply.get("done_reason","failure"),round(elapsed,2),flush=True)
        check(MODEL)
    finally:
        api("generate",dict(model=MODEL,keep_alive=0))
    validate(store,stamp)
    save_file(store/"seal.json",dict(freeze=stamp,files=manifest(out)))
    print("seal",sha(store/"seal.json"))


if __name__=="__main__":
    folder = Path(sys.argv[2])
    if sys.argv[1]=="freeze":
        freeze(folder)
    elif sys.argv[1]=="measure":
        measure(folder,sys.argv[3])
    elif sys.argv[1]=="examples":
        create(folder)
        need(manifest(folder)==load(LOCK)["inputs"],"regeneration drift")
