"""Independent oracle and post-write replay. Always charge abstentions to the full denominator."""
from collections import Counter
from copy import deepcopy
import math
from pathlib import Path
import sys

from trial_analog import (MODEL, MODELS, sha, validate, load, need, canonical, question,
                          evaluate, manifest, decode, pack)
from fixtures_analog import truth,FAMILIES
from analog_net import plan,verify_edit


def metrics(rows,key):
    pos = [r for r in rows if r["truth"]=="fault"]
    n = len(rows)
    ok = sum(x[key]==x["truth"] for x in rows)
    hit = sum(x[key]=="fault" for x in pos)
    return dict(n=n,correct=ok,accuracy=round(ok/n,6),defects=len(pos),hits=hit,
                recall=round(hit/len(pos),6),missed=len(pos)-hit,
                falseAlerts=sum(x[key]=="fault" and x["truth"]=="pass" for x in rows),
                pending=sum(x[key] not in ("pass","fault") for x in rows))


def score(store,stamp):
    cfg = validate(store,stamp)
    out = store/"measured"
    seal = load(store/"seal.json")
    need(seal["freeze"]==stamp and seal["files"]==manifest(out),"sealed predictions required")
    labels = load(store/"labels.json")
    need(canonical(labels)==cfg["labels"] and len(labels)==cfg["calls"],"key drift")
    rows = []
    maximum = 0
    for name,key in labels.items():
        before = load(store/"inputs"/(name+".json"))
        log = load(out/name/"run.json")
        after = load(out/name/"copy.json")
        req = question(before)
        need(log["request"]==req and canonical(req)==cfg["requests"][name],"wrong input")
        raw = decode(MODEL,req,log["reply"]).get("state")
        model = {"合格":"pass","故障":"fault","未知":"unknown"}.get(raw,"invalid")
        expected = truth(before,key)
        final = truth(after,key)
        for tag,obj,oracle in [("before",before,expected),("after",after,final)]:
            need(log[tag]==evaluate(obj),"replay mismatch")
            for field in ("low","high","nominal"):
                maximum = max(maximum,abs(log[tag]["spec"][field]-oracle[field]))
        action,change = plan(before)
        record = log["action"]
        need(record["applied"]==bool(change),"transaction mismatch")
        if change:
            verify_edit(before,after,change)
            need(record["ref"]==change[0] and record["value"]==change[1],"wrong part")
        else:
            need(before==after and record["action"]==action,"unexpected edit")
        q = before["checks"]["spec"]
        rows.append(dict(id=name,family=key["family"],engine=log["before"]["spec"]["state"],
            truth=expected["state"],model=model,seconds=log["seconds"],editable=bool(before["allow"]),
            action=record["action"],ref=record.get("ref"),value=record.get("value"),
            applied=record["applied"],success=bool(change) and expected["state"]=="fault" and
            final["state"]=="pass" and log["after"]["spec"]["state"]=="pass",
            cornerOnly=expected["state"]=="fault" and q["min"]<=expected["nominal"]<=q["max"]))
    faults = [r for r in rows if r["truth"]=="fault"]
    editable = [r for r in faults if r["editable"]]
    fixed = sum(x["success"] for x in faults)
    need(len(faults)==30 and len(editable)==25,"denominator")
    return dict(freeze=stamp,seal=sha(store/"seal.json"),runtime=load(out/"runtime.json"),
        engine=metrics(rows,"engine"),model=metrics(rows,"model"),modelName=MODEL,
        invalid=sum(x["model"]=="invalid" for x in rows),seconds=round(sum(r["seconds"] for r in rows),3),
        pairs={k:sum(a[k]==a["truth"] and b[k]==b["truth"] for a,b in zip(rows[::2],rows[1::2],strict=True))
               for k in ("model","engine")},maxAbsoluteDifference=maximum,
        repairs=dict(faults=len(faults),editable=len(editable),succeeded=fixed,
            overall=round(fixed/len(faults),6),withinScope=round(fixed/len(editable),6),
            actions=dict(Counter(x["action"] for x in faults)),
            unwanted=sum(x["applied"] and (not x["editable"] or x["truth"]=="pass") for x in rows)),
        cornerOnly=sum(x["cornerOnly"] for x in rows),
        families={f:dict(engine=metrics([r for r in rows if r["family"]==f],"engine"),
                     repaired=sum(r["success"] for r in rows if r["family"]==f)) for f in FAMILIES}),rows


if __name__=="__main__":
    print(pack(score(Path(sys.argv[1]),sys.argv[2])[0]).decode())
