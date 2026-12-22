"""Whole-board passive review and constrained repair, independent of injected positions."""
from pathlib import Path
from copy import deepcopy
from collections import Counter
from itertools import combinations, product
import sys
import tempfile
import argparse
import math

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"analog09"))
from analog_net import parse,pack,need,evaluate,passing,number


def slices(board):
    """Cut only at ideal rails. All remaining shared nodes belong to the same solve."""
    rails,parts = board["rails"],board["parts"]
    need(0<len(parts)<=256 and "GND" in rails,"scope")
    parent = {ref:ref for ref in parts}
    owner = {}
    def root(ref):
        while parent[ref]!=ref:
            ref = parent[ref]
        return ref
    for ref,p in parts.items():
        need(p["kind"] in ("R","C") and len(p["nodes"])==2,"invalid part")
        for node in p["nodes"]:
            if node not in rails:
                parent[root(ref)] = root(owner.setdefault(node,ref))
    groups = {}
    for ref in parts:
        groups.setdefault(root(ref),[]).append(ref)
    checks = {}
    for key,q in board["checks"].items():
        ref = q.get("resistor") if q["mode"]=="watts" else owner.get(q["node"])
        need(ref in parts,"unbound design requirement")
        checks.setdefault(root(ref),{})[key] = q
    need(set(board["loads"])<=owner.keys(),"load missing")
    for group,refs in sorted(groups.items()):
        nodes = {n for ref in refs for n in parts[ref]["nodes"]}
        yield dict(rails={n:v for n,v in rails.items() if n in nodes or n=="GND"},
                   loads={n:v for n,v in board["loads"].items() if n in nodes},
                   parts={ref:parts[ref] for ref in sorted(refs)},
                   checks=checks.get(group,{}),allow={})


def eligible(board,ref):
    part = board["parts"][ref]
    if part.get("locked"):
        return
    for sku,row in sorted(board["stock"].items()):
        if (part["kind"]==row["kind"] and row["package"]==part["package"]
                and row["stock"]>0 and row["value"]!=part["value"]
                and row.get("rating",0)>=part.get("requiredRating",0)
                and row["tol"]<=part.get("maxTol",1)):
            yield sku


def changed(board,edits):
    after = deepcopy(board)
    for ref,sku in edits.items():
        need(sku in set(eligible(board,ref)),"incompatible replacement")
        row = board["stock"][sku]
        after["parts"][ref].update(value=row["value"],tol=row["tol"],sku=sku)
    return after


def margin(checks,values):
    return min(min(values[k]["low"]-q["min"],q["max"]-values[k]["high"])/
               max(q["max"]-q["min"],1e-12) for k,q in checks.items())


def candidates(board,branch,budget):
    refs = list(branch["parts"])
    result = []
    for size in range(1,min(budget,len(refs))+1):
        for group in combinations(refs,size):
            for skus in product(*(eligible(board,r) for r in group)):
                edits = dict(zip(group,skus))
                candidate = deepcopy(branch)
                for r,sku in edits.items():
                    row = board["stock"][sku]
                    candidate["parts"][r].update(value=row["value"],tol=row["tol"])
                levels = evaluate(candidate)
                if passing(levels):
                    result.append(dict(edits=edits,margin=margin(branch["checks"],levels)))
                need(len(result)<=4096,"search too large")
    return result


def scan(board,limit=2):
    need(limit in (1,2),"one or two replacements supported")
    need(0<len(board["stock"])<=64 and board["checks"],"missing catalogue or checks")
    for row in board["stock"].values():
        need(type(row["stock"]) is int and row["stock"]>=0 and number(row["cost"])>=0
             and number(row["value"])>0 and 0<=number(row["tol"])<1,"bad stock")
    report = dict(checks={},failed=[],uncovered=[],proposals=[],localization=[],readOnly=True)
    bad = []
    for branch in slices(board):
        if not branch["checks"]:
            report["uncovered"].extend(branch["parts"])
            continue
        result = evaluate(branch)
        report["checks"].update(result)
        if not passing(result):
            bad.append(branch)
            for k,v in result.items():
                if v["state"]=="fault":
                    report["failed"].append(k)
                    report["localization"].append(dict(check=k,refs=sorted(branch["parts"]),
                        nets={r:p["nodes"] for r,p in branch["parts"].items()}))
    need(report["checks"].keys()==board["checks"].keys(),"incomplete review")
    report["failed"].sort()
    if not bad:
        report["action"] = "partial" if report["uncovered"] else "clean"
        return report
    report["action"] = "manual"
    if len(bad)>limit or report["uncovered"]:
        return report
    budget = limit-len(bad)+1
    branches = [candidates(board,b,budget) for b in bad]
    need(math.prod(map(len,branches))<=100000,"joint budget")
    options = []
    for choices in product(*branches):
        edits = {r:s for choice in choices for r,s in choice["edits"].items()}
        counts = Counter(edits.values())
        stock = board["stock"]
        if any(n>stock[s]["stock"] for s,n in counts.items()):
            continue
        cost = sum(stock[s]["cost"]*n for s,n in counts.items())
        safety = min(x["margin"] for x in choices)
        left = min(stock[s]["stock"]-n for s,n in counts.items())
        # Lexicographic priority: fewest edits, widest normalized margin, cost, availability.
        rank = [len(edits),-round(safety,10),round(cost,6),-left]
        options.append(dict(edits=edits,margin=safety,cost=cost,remaining=left,rank=rank))
    options.sort(key=lambda x:(x["rank"],sorted(x["edits"].items())))
    report["feasible"] = len(options)
    report["proposals"] = options[:5]
    if options and (len(options)==1 or options[0]["rank"]!=options[1]["rank"]):
        report["action"]="repair"
        report["selected"]=options[0]["edits"]
    elif options:
        report["action"]="ambiguous"
    return report


def verify(board,after,edits):
    need(pack(changed(board,edits))==pack(after),"collateral edit")
    need(scan(after)["action"]=="clean","unresolved or new failure")


def transaction(source,dest,post=verify):
    source,dest = Path(source),Path(dest)
    need(not dest.exists(),"output must be fresh")
    raw = source.read_bytes()
    board = parse(raw)
    report = scan(board)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        work = Path(tmp)/"result"
        work.mkdir()
        copy = work/"board.json"
        edits = report.get("selected",{})
        copy.write_bytes(pack(changed(board,edits)) if edits else raw)
        if edits:
            post(board,parse(copy.read_bytes()),edits)
            verify(board,parse(copy.read_bytes()),edits)
        need(source.read_bytes()==raw,"source drift")
        (work/"review.json").write_bytes(pack(report))
        work.rename(dest)
    return report


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("input",type=Path)
    parser.add_argument("--repair-copy",type=Path)
    a = parser.parse_args()
    result = transaction(a.input,a.repair_copy) if a.repair_copy else scan(parse(a.input.read_bytes()))
    print(pack(result).decode())
