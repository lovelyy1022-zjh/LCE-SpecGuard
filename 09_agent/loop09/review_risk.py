"""Post-unsealing development only. These are reasons to seek review, not proofs of faults."""
from collections import defaultdict,Counter
import argparse
import json
import math
from pathlib import Path

from loop_inputs import analyze,read,check,obj,save
from device_limits import wires,value,power,ground,scan
from role_spice import old


def review(before,after):
    _,prior,_=analyze(before)
    facts,parts,doc=analyze(after)
    tags=set()
    readings=scan(after)
    for record in readings:
        if record["mode"]=="i2c_pullup" and not record.get("hypothesis"):
            tags.add("unpaired bus bias")
    for model,_,pins in facts["devices"]:
        if model.upper()!="NE555":
            continue
        for pin,net in pins:
            if pin not in ("CON","CONT","CV") or not net:
                continue
            if any(net in wires(p) for p in parts.values()):
                continue
            for signal in doc["brd"].findall(".//signals/signal"):
                if signal.get("name")==net and len(signal.findall("contactref"))==1 and signal.findall("wire"):
                    tags.add("unloaded timer control stub")
    banks=defaultdict(list)
    for ref,p in parts.items():
        if p["kind"]!="C":
            continue
        q=value(p)
        prev=prior.get(ref)
        if not prev or (prev["sch"]!=p["sch"] and prev["pcb"]!=p["pcb"]):
            tags.add("inferred capacitor")
        ns=wires(p)
        if q and len(ns)==2 and any(ground(n) for n in ns) and any(power(n) or n.upper() in ("VCC","VDD") for n in ns):
            banks[tuple(sorted(ns))].append(q)
    for xs in banks.values():
        if max(xs)>=10*min(xs):
            tags.add("mixed parallel bank")
    return sorted(tags)


def replay(root,report):
    results=[]
    for row in report["rows"]:
        k=row["id"]
        if row["C"]["written"]:
            data=read(root/"inbox"/k)
            tags=review(data,read(root/"loop-verdicts"/k/"C"))
            results.append((row,tags))
    out={}
    for label,selection in (("main",lambda r:r["group"]=="main"),
                            ("residual",lambda r:r["group"]=="residual"),
                            ("triple",lambda r:r["group"]=="main" and len(r["truth"])==3)):
        records=[(row,flags) for row,flags in results if selection(row)]
        out[label]={}
        for mode in ("functional","capacitance","all"):
            c=Counter(checked=len(records),stoppedWrong=0,stoppedCorrect=0,passedCorrect=0,passedWrong=0)
            for row,tags in records:
                tags=[t for t in tags if mode=="all" or t!="mixed parallel bank"]
                if mode=="functional":
                    tags=[t for t in tags if t!="inferred capacitor"]
                c[("stopped" if tags else "passed")+("Correct" if row["C"]["ok"] else "Wrong")]+=1
                c.update(tags)
            out[label][mode]=dict(c)
    return out


def split_rc(condition,values,folder):
    """Check each independent RC response in its own time window."""
    if condition["mode"] not in ("lowpass","highpass","rc_resistor") or not 1<=len(values)<=12:
        raise ValueError("expected an isolated RC simulation")
    rows=[]
    for x in values:
        check(math.isfinite(x) and x>0,"invalid component")
        deck,plan=old._deck(condition,[x])
        batch=dict(runs=0,cacheHits=0)
        receipt={}
        raw=old.sc._measure(folder,deck,["tau_s0"],batch,receipt)
        observed=raw["tau_s0"]
        expected=plan[0]["analytic"]["tau_s"]
        rows.append(dict(si=x,measuredS=observed,analyticS=expected,backend=batch["simulator"],
                         deck=receipt["deck"],agrees=math.isclose(observed,expected,rel_tol=.001)))
    return rows


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("run",type=Path)
    cli.add_argument("output",type=Path)
    args=cli.parse_args()
    ledger=obj(args.run/"loop-report.json")
    result=dict(stage="development after unsealing",seal=ledger["seal"],replay=replay(args.run,ledger))
    retries=[]
    for row in obj(args.run/"results.json")["rows"]:
        for trial in row["trials"]:
            for sim in trial["conditions"]:
                if not sim["complete"] and sim["condition"]["mode"] in ("lowpass","highpass","rc_resistor"):
                    values=trial["values"]
                    check(len(values)==sim["count"],"missing inputs")
                    tests=split_rc(sim["condition"],values,args.run.parent/"diagnostic-rc")
                    retries.append(dict(id=row["id"],ref=trial["ref"],original=sim["reason"],tests=tests))
    result["rc"]=retries
    save(args.output,result)
    print(result["replay"])
    for entry in retries:
        print("RC",len(entry["tests"]),sum(t["agrees"] for t in entry["tests"]))
