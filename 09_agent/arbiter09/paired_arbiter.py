"""Paired case and board-level changes from a public, verified report. No network or private input."""
from collections import Counter, defaultdict
import argparse
import json
from pathlib import Path
from verify_arbiter import recount


def paired(events):
    boards=defaultdict(int)
    tab=Counter()
    for board,a,b in events:
        boards[board]+=int(b)-int(a)
        tab["both" if a and b else "oldOnly" if a else "newOnly" if b else "neither"]+=1
    n=sum(tab.values())
    return dict(n=n,old=tab["oldOnly"]+tab["both"],new=tab["newOnly"]+tab["both"],
        gained=tab["newOnly"],lost=tab["oldOnly"],boards=len(boards),
        boardsUp=sum(v>0 for v in boards.values()),boardsDown=sum(v<0 for v in boards.values()),
        deltaByBoard=dict(sorted(boards.items())))


def breakdown(rows):
    summary={}
    for group in ["main","residual"]:
        a,b=("old","new") if group=="main" else ("probe","recheck")
        pool=[r for r in rows if r["group"]==group]
        sites=[(r,x) for r in pool for x in r["truth"]]
        res=summary[group]={}
        for typ in ["lost","value","common","open","all"]:
            res[typ]=paired((r["board"],x in r[a],x in r[b]) for r,x in sites
                            if typ=="all" or x.startswith(typ+":"))
        res["alarm"]=paired((r["board"],bool(r[a]),bool(r[b])) for r in pool if r["truth"])
        res["falseAlarm"]=paired((r["board"],bool(r[a]),bool(r[b])) for r in pool if not r["truth"])
        res["unmatched"]={v:sum(len(set(r[v])-set(r["truth"])) for r in pool) for v in (a,b)}
    main=[r for r in rows if r["group"]=="main" and r["truth"]]
    for name in ("total","lost","common","triple","lost-value-open","lost-common-open","templateFree","strictPeer","noPeer"):
        pool=[r for r in main if name=="total" or (name=="triple" and len(r["truth"])==3)
              or (r[name] if name in ("templateFree","strictPeer","noPeer") else r["kind"]==name)]
        s=summary.setdefault("solutions",{})[name]={}
        for metric in ("covered","exact","correct","bad","proposed","ready"):
            def test(r,k,c,p):
                if metric=="covered":
                    return set(r["truth"])<=set(r[k])
                if metric=="exact":
                    return set(r["truth"])==set(r[k])
                if metric=="proposed":
                    return r[p]["written"]
                if metric=="ready":
                    return r[p]["ok"]
                if metric=="correct":
                    return r[c]["ok"]
                return r[c]["written"] and not r[c]["ok"]
            s[metric]=paired((r["board"],test(r,"old","control","previousCandidate"),
                               test(r,"new","final","candidate")) for r in pool)
    return summary


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    report=json.loads(args.ledger.read_bytes())
    recount(report)
    with args.output.open("x",encoding="utf8") as fp:
        json.dump(dict(seal=report["seal"],effects=breakdown(report["rows"])),fp,
                  sort_keys=True,ensure_ascii=False,indent=2)
        fp.write("\n")
