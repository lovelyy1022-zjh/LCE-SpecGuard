"""Score only after sealing. Bootstrap the paired board, not individual fields."""
from collections import Counter
from pathlib import Path
import json
import random
import sys
from statistics import median

from trial_scale import HERE, validate, inputs, read, sha, manifest, require, request, electrical
from scale import compare, decode


def metrics(rows):
    n = len(rows)
    pos = sum(x["fault"] for x in rows)
    ok = sum(x["correct"] for x in rows)
    hit = sum(x["correct"] and x["fault"] for x in rows)
    fp = sum(x["alert"] and not x["fault"] for x in rows)
    return dict(n=n,correct=ok,defects=pos,hits=hit,missed=pos-hit,falseAlerts=fp,
        pending=sum(x["pending"] for x in rows),accuracy=round(ok/n,5),
        recall=round(hit/pos,5) if pos else None,precision=round(hit/(hit+fp),5) if hit+fp else None)


def paired(left,right):
    blocks = {}
    for a,b in zip(left,right,strict=True):
        require((a["board"],a["task"],a["fault"])==(b["board"],b["task"],b["fault"]),"pair mismatch")
        blocks.setdefault(a["board"],[]).append((int(b["correct"])-int(a["correct"]),a["fault"]))
    rng = random.Random(42)
    result = {}
    for name,positive in [("accuracy",False),("recall",True)]:
        groups = [[v for v,f in block if not positive or f] for block in blocks.values()]
        values = sum(groups,[])
        sims = []
        for _ in range(10000):
            draw = sum(rng.choices(groups,k=len(groups)),[])
            if draw:
                sims.append(100*sum(draw)/len(draw))
        sims.sort()
        result[name] = dict(gains=values.count(1),losses=values.count(-1),pp=round(100*sum(values)/len(values),3),
                            interval=[round(sims[int(len(sims)*q)],3) for q in (.025,.975)])
    return result


def score(store,stamp):
    lock = validate(store,stamp)
    out = store/"measured"
    seal = read(store/"seal.json")
    require(seal["freeze"]==stamp and seal["files"]==manifest(out),"seal mismatch")
    require(sha(HERE/"key.json")==lock["key"],"key drift")
    labels = read(HERE/"key.json")
    arms,details = {},[]
    for arm,model in enumerate(lock["order"]):
        folder = out/str(arm)
        require(read(folder/"identity.json")==dict(model=model,digest=lock["models"][model]),"wrong digest")
        rows,controls,times = [],[],[]
        failed = 0
        for k,meta in lock["boards"].items():
            b,c = inputs(k,meta)
            req = request(b,c)
            log = read(folder/(k+".json"))
            require(req==log["request"],"wrong request")
            pred = decode(model,req,log["reply"])
            failed += int(not pred)
            times.append(log["elapsed"])
            y = labels[k]
            decisions = compare(pred,y["required"])
            for task,truth in y["expected"].items():
                rows.append(dict(board=k,task=task,truth=truth,answer=pred.get(task,"invalid"),
                    target=y["required"][task],fault=truth!=y["required"][task],
                    correct=truth==pred.get(task),alert=decisions[task]=="review",pending=decisions[task]=="pending"))
            for task,val in electrical(b).items():
                truth = y["rules"][task]
                controls.append(dict(board=k,task=task,fault=truth!="pass",correct=truth==val,
                    alert=val not in ("pass","pending"),pending=val=="pending"))
        require(len(times)==lock["callsPerArm"] and len(rows)==48 and len(controls)==64
                and metrics(rows)["defects"]==24,"scope")
        arms[model] = dict(semantic=metrics(rows),combined=metrics(rows+controls),
            byTask={t:metrics([x for x in rows if x["task"]==t]) for t in ("address","out","ce")},
            responses={t:dict(Counter(x["answer"] for x in rows if x["task"]==t)) for t in ("address","out","ce")},
            calls=len(times),invalid=failed,seconds=round(sum(times),3),medianSeconds=round(median(times),3))
        details.append(rows)
    summary = dict(freeze=stamp,seal=sha(store/"seal.json"),runtime=read(out/"version.json"),
        models=arms,rules=metrics(controls),delta=paired(*details),
        combinedDelta=paired(*[x+controls for x in details]))
    return summary,details


if __name__=="__main__":
    result,_ = score(Path(sys.argv[1]),sys.argv[2])
    print(json.dumps(result,ensure_ascii=False,indent=2))
