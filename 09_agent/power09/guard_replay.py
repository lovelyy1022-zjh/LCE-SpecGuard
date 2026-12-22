"""Replay the affected case families separately after the primary holdout."""
from pathlib import Path
import sys
from bench_power import (read,save,check,seal,models,source,features,electrical_data,parse_pair,
                         serial,maps,read_pair,fingerprint,evidence,HERE,digest)
from guard_power import review


def run(p):
    check(seal(p)==read(p/"seal.json"),"trial drift")
    cards=models(p/"models")
    trials=p/"guard"
    trials.mkdir()
    stress=read(p/"counterfactuals/rows.json")
    flagged=written=0
    for i,x in enumerate(stress):
        doc=parse_pair(source(p,x["board"]))
        for table in maps(doc)[:2]:
            table[x["ref"]].set("value",x["value"])
        report=review(serial(doc),cards,None,trials/f"negative{i}")
        flagged+=bool(report["findings"])
        written+=report["written"]
    result=dict(original=read(p/"counterfactuals/summary.json"),
                guarded=dict(flagged=flagged,written=written),cases=len(stress))
    cohorts=read(p/"scored.json")
    detail={}
    for arm,rows in cohorts.items():
        if arm=="arrays":
            continue
        tests=[]
        for x in rows:
            if arm=="versioned" and x["group"]!="lost":
                continue
            key=x["key"]
            data=read_pair(p/"frozen/pairs"/key)
            target=trials/(arm+key)
            known=evidence(p,x["board"]) if arm=="versioned" else None
            y=review(data,cards,known,target)
            tests.append(dict(key=key,written=y["written"],review="reviewOnly" in y,
                         issued=sorted(y["findings"])))
        detail[arm]=tests
    save(trials/"decisions.json",detail)
    truth=read(p/"frozen/labels.json")
    for arm,rows in detail.items():
        ok=0
        for row in rows:
            k=row["key"]
            if row["written"]:
                ok+=row["issued"]==truth[k]["sites"] and fingerprint(read_pair(trials/(arm+k)))==truth[k]["gold"]
        result[arm]=dict(n=len(rows),positive=sum(bool(truth[t["key"]]["sites"]) for t in rows),
                        written=sum(t["written"] for t in rows),fixed=ok,review=sum(t["review"] for t in rows))
    result["policy"]=digest((HERE/"guard_power.py").read_bytes().replace(b"\r\n",b"\n"))
    save(trials/"summary.json",result)
    print(result)


if __name__=="__main__":
    run(Path(sys.argv[1]).resolve())
