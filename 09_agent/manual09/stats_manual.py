"""Public offline metrics. Real copies deliberately excluded from all denominators."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import random
import sys

ROOT=Path(__file__).resolve().parent
TRACKS=("guarded","rule","manual")
SIGNAL={"function","uart","tolerant","standard"}
FAULTS={"high_to_low","bad_resistor","missing_pullup","missing_decoupling"}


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
    check(result["freeze"]==sha(ROOT/"freeze.json") and sha(ROOT/"key.json")==lock["key"],"lock")
    check(result["boards"].keys()==keys.keys()==lock["boards"].keys(),"board set")
    check(result["executed"] is False and result["ready"] is False,"not read-only")
    tasks,faults,positions=Counter(),Counter(),Counter()
    for k,b in result["boards"].items():
        check(sha(ROOT/"boards"/(k+".json"))==lock["boards"][k]["hash"],"input")
        check(set(b["timing"])=={"guarded","manual"},"missing arm")
        for arm,t in b["timing"].items():
            check(type(t["calls"]) is int and 0<=t["calls"]<=lock["budget"][arm],"calls")
            check(0<=t["seconds"]<1e6 and type(t["failures"]) is int and t["failures"]>=0,"runtime")
        for r,x in zip(b["items"],keys[k],strict=True):
            check(r["family"]==x["family"] and r["fault"] is (x["verdict"] in FAULTS),"binding")
            tasks[r["family"]]+=1
            if r["fault"]:
                faults[x["verdict"]]+=1
            for track in TRACKS:
                a=r[track]
                check(all(type(a[i]) is bool for i in ("correct","alert","pending","hit")),"score type")
                check(not a["pending"] or not (a["correct"] or a["alert"]),"pending")
                check(a["hit"]==(a["correct"] and r["fault"] and a["alert"]),"detected")
                check(not a["correct"] or a["alert"]==r["fault"],"wrong category")
            if x["task"]=="signal":
                endpoints=sorted(x["receivers"]+[x["driver"]])
                check(type(r["position"]) is int and r["size"]==len(endpoints) and
                      0<=r["position"]<r["size"] and endpoints[r["position"]]==x["driver"],"order")
                check(r["firstIndex"] is None or 0<=r["firstIndex"]<r["size"],"candidate")
                check(type(r["driverCorrect"]) is bool and (not r["manual"]["correct"] or r["driverCorrect"]),
                      "driver attribution")
                positions[f"{r['size']}-{r['position']}"]+=1
            if r["family"]=="function":
                check(r["rule"]["pending"] and r["source"] in {"model","pending"},"model attribution")
                if r["source"]=="model":
                    check(r["noList"] is True and r["rolesCorrect"] in (0,2),"role binding")
            else:
                check(r["rule"]==r["manual"],"unexpected model contribution")
    check(tasks==lock["tasks"] and faults==lock["defects"] and positions==lock["positions"],"scope")


def counts(rows,track):
    return dict(n=len(rows),correct=sum(x[track]["correct"] for x in rows),
                faults=sum(x["fault"] for x in rows),hits=sum(x[track]["hit"] for x in rows),
                falseAlerts=sum(x[track]["alert"] and not x["fault"] for x in rows),
                pending=sum(x[track]["pending"] for x in rows))


def compare(boards,baseline,field,draws=10000):
    data=[]
    for board in boards:
        pairs=[(x[baseline][field],x["manual"][field]) for x in board if field=="correct" or x["fault"]]
        data.append((len(pairs),sum(b and not a for a,b in pairs),sum(a and not b for a,b in pairs)))
    n,gains,losses=map(sum,zip(*data))
    rng=random.Random(42)
    samples=[]
    for _ in range(draws):
        size,a,b=map(sum,zip(*rng.choices(data,k=len(data))))
        if size:
            samples.append(100*(a-b)/size)
    samples.sort()
    return dict(n=n,gained=gains,lost=losses,pp=round(100*(gains-losses)/n,2) if n else None,
                interval=[round(samples[int((len(samples)-1)*p)],2) for p in (.025,.975)] if samples else [])


def summarize(result):
    validate(result)
    boards=[result["boards"][k] for k in sorted(result["boards"])]
    rows=[r for b in boards for r in b["items"]]
    groups,changes={},{}
    for group in ("all","signal","standard","tolerant","function","uart","power","bus"):
        sets=[[x for x in b["items"] if group=="all" or x["family"]==group or
               (group=="signal" and x["family"] in SIGNAL)] for b in boards]
        selected=[r for b in sets for r in b]
        groups[group]={t:counts(selected,t) for t in TRACKS}
        if group in ("all","signal"):
            changes[group]={t:{f:compare(sets,t,f) for f in ("correct","hit")} for t in TRACKS[:-1]}
    signals=[x for x in rows if x["family"] in SIGNAL]
    aliases=[x for x in signals if x["family"]=="function"]
    order={}
    for position in (0,1):
        selected=[r for r in aliases if r["position"]==position]
        order[str(position)]={k:counts(selected,k) for k in ("guarded","manual")}
    return dict(groups=groups,changes=changes,functionByTruePosition=order,
                firstA=sum(r["firstIndex"]==0 for r in signals),
                oldSourceHits=sum(r["firstIndex"]==r["position"] for r in signals),
                newSourceHits=sum(r["driverCorrect"] for r in signals),
                individualPinHits=sum(r.get("rolesCorrect",0) for r in aliases),
                oldReversed=sum(r["rechecked"] for r in signals),
                timing={arm:{f:round(sum(b["timing"][arm][f] for b in boards),2)
                        for f in ("calls","seconds","failures")} for arm in ("guarded","manual")})


if __name__=="__main__":
    print(json.dumps(summarize(read(Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/"paired.json")),indent=2))
