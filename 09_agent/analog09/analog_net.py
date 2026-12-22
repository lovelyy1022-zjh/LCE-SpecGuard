"""Linear passive network review with explicit sources and a bounded component catalogue."""
from copy import deepcopy
from itertools import product
from pathlib import Path
import argparse
import json
import math
import os
import tempfile

HERE = Path(__file__).resolve().parent


def need(ok, message):
    if not ok:
        raise ValueError(message)


def number(x):
    need(type(x) in (float,int) and math.isfinite(x), "nonfinite quantity")
    return float(x)


def parse(raw):
    def distinct(pairs):
        need(len(dict(pairs))==len(pairs),"duplicate key")
        return dict(pairs)
    return json.loads(raw,object_pairs_hook=distinct)


def pack(data):
    return (json.dumps(data,ensure_ascii=False,sort_keys=True,allow_nan=False,indent=2)+"\n").encode()


def solve(matrix):
    # Complex nodal admittance, with prescribed voltages eliminated from the RHS.
    for j in range(len(matrix)):
        pivot = max(range(j,len(matrix)),key=lambda r:abs(matrix[r][j]))
        matrix[j],matrix[pivot] = matrix[pivot],matrix[j]
        d = matrix[j][j]
        need(abs(d)>1e-15,"floating or singular subnetwork")
        matrix[j] = [x/d for x in matrix[j]]
        for i,row in enumerate(matrix):
            if i!=j:
                matrix[i] = [x-y*row[j] for x,y in zip(row,matrix[j],strict=True)]
    return [row[-1] for row in matrix]


def simulate(case,values,freq):
    fixed = case["rails"]
    nodes = {n for p in case["parts"].values() for n in p["nodes"]}
    need(set(case["loads"])<=nodes,"isolated current sink")
    free = sorted(nodes-fixed.keys())
    pos = {n:i for i,n in enumerate(free)}
    m = [[0j]*len(pos)+[-case["loads"].get(n,0)] for n in free]
    for ref,p in case["parts"].items():
        a,b = p["nodes"]
        y = 1/values[ref] if p["kind"]=="R" else 2j*math.pi*freq*values[ref]
        for u,v in [(a,b),(b,a)]:
            if u in pos:
                row = m[pos[u]]
                row[pos[u]] += y
                if v in pos:
                    row[pos[v]] -= y
                else:
                    row[-1] += y*fixed[v]
    return {**fixed,**dict(zip(free,solve(m),strict=True))}


def measure(q,volts,parts,values):
    mode = q["mode"]
    if mode=="watts":
        p = parts[q["resistor"]]
        need(p["kind"]=="R","power requires resistor")
        a,b = p["nodes"]
        return abs(volts[a]-volts[b])**2/values[q["resistor"]]
    level = volts[q["node"]]
    if mode=="volts":
        return level.real
    if mode=="headroom":
        return level.real-number(q["regulated"])-number(q["dropout"])
    need(mode=="gain","unknown metric")
    return abs(level)/abs(volts[q["input"]])


def validate(case):
    parts,rails = case["parts"],case["rails"]
    need(0<len(parts)<=64 and rails.get("GND")==0,"size or reference")
    nodes = set(rails)
    for v in rails.values():
        number(v)
    for ref,p in parts.items():
        a,b = p["nodes"]
        need(a!=b and p["kind"] in ("R","C") and number(p["value"])>0,"bad component")
        need(0<=number(p["tol"])<1,"tolerance")
        nodes.update((a,b))
    need(all(isinstance(x,str) and x for x in nodes),"bad net")
    for n,value in case["loads"].items():
        need(n not in rails and number(value)>=0,"bad load")
    need(0<len(case["checks"])<=16,"check count")
    for q in case["checks"].values():
        need(number(q["min"])<=number(q["max"]),"range")
        if q["mode"]=="gain":
            need(number(q["hz"])>0 and rails[q["input"]]!=0 and not case["loads"] and
                 all(v==0 or n==q["input"] for n,v in rails.items()),"single AC source required")
        else:
            need(q.get("hz",0)==0,"DC only")
    for ref,values in case["allow"].items():
        need(ref in parts and len(values)<=16 and all(number(x)>0 for x in values),"bad substitution")
    need(sum(len(x) for x in case["allow"].values())<=32,"catalogue limit")


def evaluate(case):
    validate(case)
    parts = case["parts"]
    dims = [k for k,p in parts.items() if p["tol"]]
    need(len(dims)<=10,"corner budget")
    points = {name:[] for name in case["checks"]}
    for signs in [(0,)*len(dims),*product([-1,1],repeat=len(dims))]:
        values = {k:p["value"] for k,p in parts.items()}
        for ref,sign in zip(dims,signs,strict=True):
            values[ref] *= 1+sign*parts[ref]["tol"]
        cache = {}
        for name,q in case["checks"].items():
            hz = q.get("hz",0)
            if hz not in cache:
                cache[hz] = simulate(case,values,hz)
            val = measure(q,cache[hz],parts,values)
            points[name].append(number(val))
    result = {}
    for name,levels in points.items():
        q = case["checks"][name]
        lo,hi = min(levels),max(levels)
        result[name] = dict(nominal=levels[0],low=lo,high=hi,
            state="pass" if lo>=q["min"]-1e-12 and hi<=q["max"]+1e-12 else "fault")
    return result


def passing(result):
    return bool(result) and all(r["state"]=="pass" for r in result.values())


def plan(case):
    if passing(evaluate(case)):
        return "clean",None
    possible = []
    for ref,options in case["allow"].items():
        for value in sorted(set(options)):
            if value==case["parts"][ref]["value"]:
                continue
            candidate = deepcopy(case)
            candidate["parts"][ref]["value"] = value
            if passing(evaluate(candidate)):
                possible.append((ref,value))
    if len(possible)!=1:
        return ("ambiguous" if possible else "no-authorized-solution"),None
    return "candidate",possible[0]


def verify_edit(before,after,change):
    ref,value = change
    need(value in before["allow"][ref] and before["parts"][ref]["value"]!=value,"unauthorized")
    expected = deepcopy(before)
    expected["parts"][ref]["value"] = value
    need(pack(expected)==pack(after),"unselected change")
    need(passing(evaluate(after)),"failed recheck")


def transact(source,dest,check=verify_edit):
    """Fresh output directory, immutable source. Publish only after serialized verification."""
    source,dest = Path(source),Path(dest)
    raw = source.read_bytes()
    case = parse(raw)
    action,change = plan(case)
    dest.mkdir()
    work = dest/"copy.json"
    work.write_bytes(raw)
    if not change:
        return dict(action=action,applied=False)
    ref,value = change
    after = deepcopy(case)
    after["parts"][ref]["value"] = value
    candidate = dest/"staged.json"
    try:
        candidate.write_bytes(pack(after))
        check(case,parse(candidate.read_bytes()),change)
        need(source.read_bytes()==raw,"source drift")
        os.replace(candidate,work)
        verify_edit(case,parse(work.read_bytes()),change)
    except BaseException:
        work.write_bytes(raw)
        candidate.unlink(missing_ok=True)
        need(work.read_bytes()==raw,"rollback failure")
        raise
    return dict(action="repaired",applied=True,ref=ref,value=value)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("network",type=Path)
    parser.add_argument("--repair-copy",type=Path)
    args = parser.parse_args()
    data = parse(args.network.read_bytes())
    result = dict(checks=evaluate(data),proposal=plan(data))
    if args.repair_copy:
        result["transaction"] = transact(args.network,args.repair_copy)
    print(json.dumps(result,ensure_ascii=False,indent=2))
