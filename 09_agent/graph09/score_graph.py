"""Replay frozen predictions. The unit for uncertainty and flip tests is a circuit pair."""
from pathlib import Path
import json
import sys
from trial_graph import (validate, load_case, HERE, audit, old_result, read, sha, manifest, require,
                         MODELS, WORDS, canonical, question)
from scale import FIELDS, decode
from score_scale import metrics, paired


def pins(board):
    return {part["designator"]+"."+p["pinNumber"]:p["net"]
            for part in board["components"] for p in part["pins"]}


def verify_pair(left,right):
    (a,c,y),(b,d,z) = left,right
    x,w = pins(a),pins(b)
    require(c==d and x.keys()==w.keys() and {k for k in x if x[k]!=w[k]}=={y["edited"]},
            "not a single edit")
    require(y["target"]==z["target"] and y["rules"]==z["rules"] and y["scope"]==z["scope"] and
            y["edited"]==z["edited"] and {k for k in y["expected"] if y["expected"][k]!=z["expected"][k]}
            =={c["ref"]}, "counterfactual drift")


def summarize(rows):
    pairs = list(zip(rows[::2],rows[1::2],strict=True))
    require(all(x["board"]==y["board"] and x["fault"]!=y["fault"] for x,y in pairs),"bad pairing")
    return dict(target=metrics(rows),flips=sum(x["correct"] and y["correct"] for x,y in pairs),
        constant=sum(not x["pending"] and x["answer"]==y["answer"] for x,y in pairs),
        byScope={k:metrics([r for r in rows if r["scope"]==k]) for k in ("shared","extended")},
        byTask={k:metrics([r for r in rows if r["task"]==k]) for k in FIELDS})


def score(store,stamp):
    lock = validate(store,stamp)
    out = store/"measured"
    seal = read(store/"seal.json")
    require(seal["freeze"]==stamp and seal["files"]==manifest(out),"seal drift")
    labels = read(store/"labels.json")
    require(canonical(labels)==lock["labels"],"label drift")
    cases = {k:(*load_case(store/"inputs",k),labels[k]) for k in sorted(lock["cases"])}
    require(len(cases)==48,"incomplete")
    for k in list(cases)[::2]:
        verify_pair(cases[k],cases[k[:-1]+"b"])
    rows = {arm:[] for arm in ("old","graph",*lock["order"])}
    timing = {m:[] for m in MODELS}
    controls = []
    stable = 0
    for k,(b,c,y) in cases.items():
        record = read(out/(k+".json"))
        require(record==dict(old=old_result(b,c),graph=audit(b,c["samples"])),"engine drift")
        graph = record["graph"]
        require(graph["rules"]==record["old"]["rules"] and graph["rules"].keys()==y["rules"].keys(),"rule scope")
        ref,t = c["ref"],c["task"]
        truth = y["expected"][ref]
        stable += sum(graph["states"][r]["state"]==v for r,v in y["expected"].items() if r!=ref)
        for net,expected in y["rules"].items():
            val = graph["rules"][net]
            controls.append(dict(board=k[:-1],task=net,correct=val==expected,fault=expected!="pass",
                                 alert=val not in ("pass","pending"),pending=val=="pending"))
        pred = dict(old=record["old"]["state"],graph=graph["states"][ref]["state"])
        for i,model in enumerate(lock["order"]):
            folder = out/str(i)
            require(read(folder/"identity.json")==dict(model=model,digest=MODELS[model]),"model mismatch")
            log = read(folder/(k+".json"))
            req = question(b,c)
            require(req==log["request"] and canonical(req)==lock["cases"][k]["requestHash"],"prompt drift")
            answer = decode(model,req,log["reply"]).get("answer")
            pred[model] = FIELDS[t][WORDS[t].index(answer)] if answer else "invalid"
            timing[model].append(log["elapsed"])
        for arm,value in pred.items():
            pending = value in ("invalid","unknown")
            rows[arm].append(dict(board=k[:-1],case=k,scope=y["scope"],task=t,truth=truth,answer=value,
                target=y["target"],fault=truth!=y["target"],correct=value==truth,pending=pending,
                alert=not pending and value!=y["target"]))
    arms = {k:summarize(v) for k,v in rows.items()}
    for m,seconds in timing.items():
        arms[m].update(calls=len(seconds),seconds=round(sum(seconds),3),
                       invalid=sum(x["answer"]=="invalid" for x in rows[m]))
    for arm in ("old","graph"):
        arms[arm]["combined"] = metrics(rows[arm]+controls)
    return dict(freeze=stamp,seal=sha(store/"seal.json"),runtime=read(out/"runtime.json"),
        arms=arms,controls=metrics(controls),otherStatesCorrect=stable,otherStates=96,
        targetDelta=paired(rows["old"],rows["graph"]),
        combinedDelta=paired(rows["old"]+controls,rows["graph"]+controls)),rows


if __name__=="__main__":
    print(json.dumps(score(Path(sys.argv[1]),sys.argv[2])[0],indent=2))
