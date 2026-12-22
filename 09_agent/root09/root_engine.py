"""Local operating-point probes with independent constraints for fault isolation."""
from itertools import product, combinations
from collections import Counter
from copy import deepcopy
from pathlib import Path
import sys
import math
import tempfile
import argparse

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"board09"))
from board_scan import need,number,pack,parse,eligible,changed
from fixtures_board import item


def response(mode,v,x):
    a=v[0]
    if mode=="divider":
        return x*v[1]/sum(v),x/sum(v)
    if mode=="feedback":
        return x*(1+a/v[1]),x/v[1]
    if mode=="filter":
        return 1/(2*math.pi*a*v[1]),x/a
    if mode=="sink":
        return (x/a,)
    if mode=="shunt":
        return (x*x*a,)
    if mode=="bank":
        return (x/sum(v),)
    raise ValueError("unsupported operating point")


def observe(board,block,updates=None,primary=False):
    values=[]
    for r in block["refs"]:
        p=board["stock"][updates[r]] if updates and r in updates else board["parts"][r]
        a,t=number(p["value"]),number(p["tol"])
        need(a>0 and 0<=t<1,"invalid part")
        values.append((a*(1-t),a*(1+t)))
    results=[response(block["mode"],v,number(block["drive"])) for v in product(*values)]
    limits=block["limits"]
    need(len(results[0])==len(limits),"incomplete thresholds")
    rows=[]
    for i,(lo,hi) in enumerate(limits[:1] if primary else limits):
        need(number(lo)<number(hi),"bad limits")
        low,high=min(p[i] for p in results),max(p[i] for p in results)
        rows.append(dict(low=low,high=high,margin=min(low-lo,hi-high)/(hi-lo)))
    return rows


def worst(rows):
    return min(v["margin"] for v in rows)


def inspect_board(b,primary=False):
    parts,stock=b["parts"],b["stock"]
    need(0<len(parts)<=256 and 0<len(stock)<=96,"size")
    for p in stock.values():
        need(number(p["value"])>0 and 0<=number(p["tol"])<1 and
             number(p["cost"])>=0 and type(p["stock"]) is int and p["stock"]>=0,"stock")
    owner,readings,failed={}, {}, []
    for k,g in b["blocks"].items():
        refs=g["refs"]
        need(0<len(refs)<=6 and len(refs)==len(set(refs)),"probe size")
        kinds="".join(parts[r]["kind"] for r in refs)
        expect={"divider":"RR","feedback":"RR","filter":"RC","sink":"R","shunt":"R","bank":"C"*len(refs)}
        need(kinds==expect[g["mode"]],"probe type")
        for r in refs:
            need(r not in owner,"overlapping probes")
            owner[r]=k
        readings[k]=observe(b,g,primary=primary)
        if worst(readings[k]) < -1e-10:
            failed.append(k)
    out=dict(readings=readings,failed=sorted(failed),unassessed=sorted(parts.keys()-owner.keys()),
             candidates={},selected={},action="manual",releaseReady=False)
    if not failed:
        out["action"]="partial" if out["unassessed"] else "clean"
        return out
    if len(failed)>2:
        return out
    pools=[]
    for k in sorted(failed):
        block=b["blocks"][k]
        opts=[]
        for n in range(1,4-len(failed)):
            for group in combinations(sorted(block["refs"]),n):
                for skus in product(*(eligible(b,r) for r in group)):
                    change=dict(zip(group,skus))
                    margin=worst(observe(b,block,change,primary))
                    if margin>=-1e-10:
                        opts.append((change,margin))
        out["candidates"][k]=sorted({r for e,_ in opts for r in e})
        pools.append(opts)
    need(math.prod(map(len,pools))<=100000,"joint budget")
    plans=[]
    for choice in product(*pools):
        edits={r:s for edit,_ in choice for r,s in edit.items()}
        use=Counter(edits.values())
        remaining=min(stock[s]["stock"]-n for s,n in use.items())
        if remaining<0:
            continue
        cost=sum(stock[s]["cost"]*n for s,n in use.items())
        rank=(len(edits),-round(min(m for _,m in choice),10),round(cost,6),-remaining)
        plans.append((rank,edits))
    if not plans:
        return out
    plans.sort(key=lambda x:x[0])
    best,proposal=plans[0]
    roots={tuple(sorted(e)) for rank,e in plans if rank[0]==best[0]}
    out["alternatives"]=[list(group) for group in sorted(roots)]
    out["proposals"]=[dict(rank=list(rank),edits=e) for rank,e in plans[:4]]
    # Inventory and price may break ties between parts at one site, never decide the root cause.
    if len(roots)>1 or (len(plans)>1 and plans[1][0]==best):
        out["action"]="ambiguous"
    else:
        out.update(action="repair",selected=proposal)
    return out


def verify(b,after,report):
    edits=report["selected"]
    need(report==inspect_board(b),"stale plan")
    need(pack(changed(b,edits))==pack(after),"collateral change")
    if edits:
        check=inspect_board(after)
        need(not check["failed"] and check["unassessed"]==report["unassessed"],"postcheck")


def transact(src,dest):
    raw=src.read_bytes()
    b=parse(raw)
    need(not dest.exists(),"output exists")
    report=inspect_board(b)
    with tempfile.TemporaryDirectory(dir=dest.parent) as t:
        stage=Path(t)/"copy"
        stage.mkdir()
        p=stage/"board.json"
        p.write_bytes(pack(changed(b,report["selected"])) if report["selected"] else raw)
        verify(b,parse(p.read_bytes()),report)
        need(src.read_bytes()==raw,"source drift")
        (stage/"report.json").write_bytes(pack(report))
        stage.rename(dest)
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("board",type=Path)
    parser.add_argument("--repair-copy",type=Path)
    args=parser.parse_args()
    result=transact(args.board,args.repair_copy) if args.repair_copy else inspect_board(parse(args.board.read_bytes()))
    print(pack(result).decode())
