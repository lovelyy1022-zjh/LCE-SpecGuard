"""Post-hoc diagnostic on the same boards. Never included in the fresh score."""
from pathlib import Path
import json
import sys
import time
from statistics import median

from catalog_scale import (HERE, BME, TP, TIMER, EXTRA, encode, require, manifest, save, read, sha,
                           canonical)
from scale import projection, compare, check, api, decode, MODELS, OPTIONS, RULES, FIELDS
from manual import legacy
from trial_scale import WARM, LOCK, inputs, validate
from score_scale import metrics, paired

WORDS = dict(address=["0x76","0x77","未知"],out=["低","高","未知"],ce=["禁止","允许","未知"])


def questions(b,c):
    data = projection(b,c)
    gates = {g["Y"]:g["A"] for g in data["inverters"]}
    def describe(net):
        # Describe electrically verified paths, without computing the target value.
        path = []
        while net in gates:
            path.append(f"{net}由{gates[net]}经一级反相器输出")
            net = gates[net]
        return "，".join(reversed(path))
    dev = data["devices"]
    s,t,p = dev[BME],dev[TIMER],dev[TP]
    signals = "GND为低电平，3V3和5V为高电平。每级反相器把高变低、低变高。"
    specs = {
        "address":(signals+"BME280处于I2C模式，SDO低则地址为0x76，高则为0x77。",
                   f"{s['ref']} 的SDO接{s['SDO']}。{describe(s['SDO'])}。七位地址是多少？"),
        "out":(RULES[3]+"GND表示复位有效，5V表示复位无效。",
               f"{t['ref']} 的RESET接{t['RESET']}，CONT为{t['control_mV']}毫伏，"
               f"TRIG和THRES同为{t['node_mV']}毫伏。OUT输出高还是低？"),
        "ce":(signals+"TP4056的CE为高时允许充电，为低时禁止充电。",
              f"{p['ref']} 的CE接{p['CE']}。{describe(p['CE'])}。仅依据CE，允许还是禁止充电？")}
    return {k:dict(messages=[dict(role="user",content=rule+question+
            "返回JSON字段answer，取值为"+"、".join(WORDS[k])+"。仅在资料不足时选未知。")],
            format=legacy.schema(answer=WORDS[k]),stream=False,think=False,options=OPTIONS,keep_alive="5m")
            for k,(rule,question) in specs.items()}


def schedule(lock,store):
    seen = set(read(store/"past.json"))|{x["requestHash"] for x in lock["boards"].values()}
    for k,meta in lock["boards"].items():
        for task,req in questions(*inputs(k,meta)).items():
            require(canonical(req) not in seen,"duplicate diagnostic")
            seen.add(canonical(req))
            yield k,task,req


def measure(store,stamp):
    lock = validate(store,stamp)
    require(read(store/"seal.json")["files"]==manifest(store/"measured"),"primary missing")
    out = store/"diagnostic"
    out.mkdir()
    jobs = list(schedule(lock,store))
    protocol = dict(primary=sha(store/"seal.json"),freeze=stamp,script=sha(Path(__file__)),
        order=list(reversed(MODELS)),requests=[canonical(x[2]) for x in jobs])
    save(store/"diagnostic-plan.json",protocol)
    for arm,model in enumerate(protocol["order"]):
        folder = out/str(arm)
        folder.mkdir()
        check(model)
        try:
            save(folder/"warm.json",api("chat",dict(model=model,**WARM)))
            for k,task,req in jobs:
                t = time.monotonic()
                try:
                    reply = api("chat",dict(model=model,**req))
                except Exception as exc:
                    reply = dict(error=type(exc).__name__)
                elapsed = time.monotonic()-t
                save(folder/f"{k}-{task}.json",dict(request=req,reply=reply,elapsed=elapsed))
                print(model,k,task,reply.get("done_reason","failed"),round(elapsed,2),flush=True)
            check(model)
        finally:
            api("generate",dict(model=model,keep_alive=0))
    require(sha(Path(__file__))==protocol["script"],"script drift")
    save(store/"diagnostic-seal.json",dict(plan=sha(store/"diagnostic-plan.json"),files=manifest(out)))


def score_split(store,stamp):
    lock = validate(store,stamp)
    out = store/"diagnostic"
    seal = read(store/"diagnostic-seal.json")
    plan = read(store/"diagnostic-plan.json")
    jobs = list(schedule(lock,store))
    require(seal["plan"]==sha(store/"diagnostic-plan.json") and seal["files"]==manifest(out)
        and plan["primary"]==sha(store/"seal.json") and plan["freeze"]==stamp
        and plan["requests"]==[canonical(x[2]) for x in jobs] and plan["script"]==sha(Path(__file__))
        and plan["order"]==list(reversed(MODELS)) and sha(HERE/"key.json")==lock["key"], "drift")
    labels = read(HERE/"key.json")
    arms,details = {},{}
    for arm,model in enumerate(plan["order"]):
        rows,times = [],[]
        invalid = 0
        for k,task,req in jobs:
            log = read(out/str(arm)/f"{k}-{task}.json")
            require(log["request"]==req,"question drift")
            times.append(log["elapsed"])
            answer = decode(model,req,log["reply"]).get("answer")
            invalid += int(answer is None)
            value = FIELDS[task][WORDS[task].index(answer)] if answer else "invalid"
            y = labels[k]
            decision = compare({task:value},y["required"])[task]
            truth = y["expected"][task]
            target = y["required"][task]
            rows.append(dict(board=k,task=task,truth=truth,target=target,answer=value,
                fault=truth!=target,correct=truth==value,alert=decision=="review",pending=decision=="pending"))
        arms[model] = dict(semantic=metrics(rows),calls=len(times),invalid=invalid,
            byTask={t:metrics([x for x in rows if x["task"]==t]) for t in FIELDS},
            seconds=round(sum(times),3),medianSeconds=round(median(times),3))
        details[model] = rows
    return dict(scope="post-hoc, reused boards",models=arms,delta=paired(*(details[m] for m in MODELS)),
        script=plan["script"],seal=sha(store/"diagnostic-seal.json")),details


if __name__=="__main__":
    if sys.argv[1]=="measure":
        measure(Path(sys.argv[2]),sys.argv[3])
    elif sys.argv[1]=="score":
        print(json.dumps(score_split(Path(sys.argv[2]),sys.argv[3])[0],ensure_ascii=False,indent=2))
