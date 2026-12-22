"""Public paired analysis with board-level resampling. No private dependencies."""
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import random
import sys

ROOT=Path(__file__).resolve().parent
FAULTS={"high_to_low","missing_pullup","bad_resistor","missing_decoupling"}
SIGNALS={"uart","spi","function"}


def check(ok,why):
    if not ok:
        raise ValueError(why)


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate(result):
    lock=read(ROOT/"freeze.json")
    keys=read(ROOT/"key.json")
    check(sha(ROOT/"freeze.json")==result["freeze"] and sha(ROOT/"key.json")==lock["key"],"lock")
    check(result["ready"] is False and result["executed"] is False,"usage")
    check(keys.keys()==result["boards"].keys()==lock["boards"].keys(),"board set")
    tasks,defects=Counter(),Counter()
    for name,b in result["boards"].items():
        check(sha(ROOT/"boards"/(name+".json"))==lock["boards"][name]["hash"],"board")
        check(set(b["timing"])=={"old","joint"},"arm missing")
        for arm,t in b["timing"].items():
            check(type(t["calls"]) is int and 0<=t["calls"]<=lock["budget"][arm],"budget")
            check(type(t["failures"]) is int and t["failures"]>=0 and
                  math.isfinite(t["seconds"]) and t["seconds"]>=0,"runtime")
        for x,k in zip(b["items"],keys[name],strict=True):
            check(x["family"]==k["family"] and x["fault"] is (k["verdict"] in FAULTS),"wrong object")
            tasks[k["family"]]+=1
            if x["fault"]:
                defects[k["verdict"]]+=1
            signal=x["family"] in SIGNALS
            check(signal==("model" in x),"wrong model scope")
            for track in ("old","joint","rule")+(("model",) if signal else ()):
                a=x[track]
                check(all(type(a[k]) is bool for k in ("correct","alert","hit")),"non-boolean")
                check(a["hit"]==(a["correct"] and a["alert"] and x["fault"]),"unearned recall")
                if track!="old":
                    check(type(a["pending"]) is bool and not (a["pending"] and (a["correct"] or a["alert"])),"pending")
                    check(not a["correct"] or a["alert"]==x["fault"],"verdict")
            if signal:
                check(x["source"] in ("rule","agreement","model-direction","pending"),"source")
                check(all(type(x[k]) is bool for k in ("recheck","modelDriver","jointDriver")),"bad link")
                check(not x["model"]["correct"] or x["modelDriver"],"wrong driver")
                check(not x["joint"]["correct"] or x["jointDriver"],"wrong pair")
                if x["source"]=="model-direction":
                    check(x["recheck"] and x["rule"]["pending"] and x["modelDriver"]==x["jointDriver"],
                          "unsupported model resolution")
                else:
                    check(x["rule"]==x["joint"],"overrode rule")
            else:
                check(x["rule"]==x["joint"],"electrical attribution")
    check(tasks==lock["tasks"] and defects==lock["defects"],"totals")
    return keys


def counts(rows,track):
    return dict(n=len(rows),correct=sum(x[track]["correct"] for x in rows),
                defects=sum(x["fault"] for x in rows),hits=sum(x[track]["hit"] for x in rows),
                falseAlerts=sum(x[track]["alert"] and not x["fault"] for x in rows),
                normalCorrect=sum(x[track]["correct"] and not x["fault"] for x in rows),
                pending=sum(x[track]["pending"] for x in rows) if track!="old" else None)


def delta(rows,track,field):
    pairs=[(x[track][field],x["joint"][field]) for x in rows if field=="correct" or x["fault"]]
    gained=sum(b and not a for a,b in pairs)
    lost=sum(a and not b for a,b in pairs)
    return dict(n=len(pairs),gained=gained,lost=lost,
                pp=round(100*(gained-lost)/len(pairs),2) if pairs else None)


def bootstrap(boards,track,field,draws=10000):
    data=[delta(b,track,field) for b in boards]
    rng=random.Random(42)
    samples=[]
    for _ in range(draws):
        sample=rng.choices(data,k=len(data))
        n=sum(x["n"] for x in sample)
        if n:
            samples.append(100*sum(x["gained"]-x["lost"] for x in sample)/n)
    samples.sort()
    return [round(samples[int((len(samples)-1)*q)],2) for q in (0.025,0.975)] if samples else []


def summarize(result):
    keys=validate(result)
    boards=[result["boards"][k] for k in sorted(keys)]
    rows=[x for b in boards for x in b["items"]]
    signals=[x for x in rows if x["family"] in SIGNALS]
    groups={}
    for group in ("all","signal","uart","spi","function","bus","power"):
        selected=rows if group=="all" else signals if group=="signal" else [x for x in rows if x["family"]==group]
        tracks=["old","rule","joint"]+(["model"] if group in SIGNALS|{"signal"} else [])
        groups[group]={t:counts(selected,t) for t in tracks}
    changes={}
    for group in ("all","signal"):
        sets=[[x for x in b["items"] if group=="all" or x["family"] in SIGNALS] for b in boards]
        selected=[x for b in sets for x in b]
        changes[group]={t:{k:dict(delta(selected,t,k),interval=bootstrap(sets,t,k))
                            for k in ("correct","hit")} for t in groups[group] if t!="joint"}
    return dict(groups=groups,changes=changes,
                drivers={k:sum(x[k] for x in signals) for k in ("modelDriver","jointDriver","recheck")},
                route=dict(Counter(x["source"] for x in signals)),
                timings={a:{k:round(sum(b["timing"][a][k] for b in boards),2)
                       for k in ("calls","seconds","failures")} for a in ("old","joint")},
                wallSeconds=result["seconds"])


if __name__=="__main__":
    print(json.dumps(summarize(read(Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/"paired.json")),indent=2))
