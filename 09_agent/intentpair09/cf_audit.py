"""Independent post-write audit. Takes two byte pairs. No previous findings, GPT or BOM.

Reduce each connected linear RC component to the two terminals being tested.
The excitation is a differential 1 V small-signal probe, not a supply rating.
"""
from collections import Counter, defaultdict
from math import isfinite, pi
import re

from pair_inputs import analyze, b
from rated_guard import rated


def _solve(a, rhs):
    n=len(a)
    m=[row+[rhs[i]] for i,row in enumerate(a)]
    for i in range(n):
        best=max(range(i,n),key=lambda j: abs(m[j][i]))
        m[i],m[best]=m[best],m[i]
        if abs(m[i][i])<1e-22:
            raise ArithmeticError("singular passive network")
        for k in range(i+1,n):
            if m[k][i]:
                x=m[k][i]/m[i][i]
                for j in range(i,n+1):
                    m[k][j]-=x*m[i][j]
    v=[0j]*n
    for i in reversed(range(n)):
        v[i]=(m[i][n]-sum(m[i][j]*v[j] for j in range(i+1,n)))/m[i][i]
    return v


def admittance(edges, pair):
    """Reduce the network outside the driven port, excluding direct parallels."""
    x,y=pair
    neighbors=defaultdict(dict)
    for (a,c),z in edges.items():
        if (a,c)==pair:
            continue
        neighbors[a][c]=z
        neighbors[c][a]=z
    seen={x}
    todo=[x]
    while todo:
        for q in neighbors[todo.pop()]:
            if q==y or q in seen:
                continue
            seen.add(q)
            todo.append(q)
    if not any(y in neighbors[i] for i in seen):
        return 0j
    keys=sorted(seen-{x})
    matrix=[[sum(neighbors[i].values()) if i==j else -neighbors[i].get(j,0j) for j in keys]
            for i in keys]
    voltages=_solve(matrix,[neighbors[i].get(x,0j) for i in keys])
    return sum(neighbors[x].get(i,0j)*(1-v) for i,v in zip(keys,voltages))


def sweep(branches,hz):
    bypair=defaultdict(complex)
    shunt={}
    for r,(kind,pair,q) in branches.items():
        shunt[r]=1/q if kind=="R" else 2j*pi*hz*q*1e-12
        bypair[pair]+=shunt[r]
    outside={}
    for pair in bypair:
        try:
            outside[pair]=admittance(bypair,pair)
        except ArithmeticError:
            outside[pair]=None
    result={}
    for r,(kind,pair,q) in branches.items():
        if outside[pair] is None:
            continue
        own=shunt[r]
        base=outside[pair]+bypair[pair]
        # Remove the device, then halve and double its value respectively.
        row=[abs(base),abs(base-own),abs(base+(1 if kind=="R" else -.5)*own),
             abs(base+(-.5 if kind=="R" else 1)*own)]
        if all(map(isfinite,row)) and row[0]>0:
            result[r]=row
    return result


def parse(data):
    facts,parts,doc=analyze(data)
    sch,brd,actual=b._objects(doc)
    values={}
    faults=set()
    for r in sorted(parts):
        k=parts[r]["kind"]
        if k not in ("R","C"):
            continue
        want={pad:net for pad,(net,_) in parts[r]["pads"].items()}
        actual_edges=[(c.get("pad"),n) for n,_,c in actual[r]]
        if (len(set(want.values()))!=2 or len(want)!=2 or
            Counter(actual_edges)!=Counter(list(want.items())) or parts[r]["ambiguous"]):
            faults.add((r,"contact"))
            continue
        a=rated(sch[r].get("value",""),k) if r in sch else None
        c=rated(brd[r].get("value",""),k) if r in brd else None
        if not a or a!=c or not 0<float(a[0])<1e15:
            faults.add((r,"unresolved"))
            continue
        values[r]=(k,tuple(sorted(want.values())),float(a[0]))
    return facts["devices"],values,faults,doc


def _g(n):
    return bool(re.fullmatch("GND|AGND|DGND|0|VSS",n.upper()))


def _supply(n):
    return bool(re.fullmatch(r"\+?(?:VCC|VDD|3V3|5V|3\.3V|VBUS|VIN|VIO|VDDIO|[0-9]+V[0-9]*)",n.upper()))


def constraints(devices,netlist,doc):
    """Re-infer endpoint duties from pins, not the repair engine's selected role."""
    reasons=set()
    balanced=set()
    seen=Counter(n for _,pair,_ in netlist.values() for n in pair)
    for model,mark,pairs in devices:
        pins={p.upper():n for p,n in pairs if n}
        if "SDA" in pins and "SCL" in pins and pins["SDA"]!=pins["SCL"]:
            def bias(key):
                return [(n,q) for k,xy,q in netlist.values() if k=="R" and pins[key] in xy
                        for n in xy if n!=pins[key] and _supply(n)]
            a,c=bias("SDA"),bias("SCL")
            if bool(a)!=bool(c):
                reasons.add("unpaired bus bias")
            if len(a)==len(c)==1 and a[0][0]==c[0][0] and max(a[0][1],c[0][1])>=10*min(a[0][1],c[0][1]):
                reasons.add("unbalanced bus bias")
        if any(re.fullmatch("(NE|LM|TLC)?555[A-Z]*",s.upper()) for s in (model,mark) if s):
            for key in ("CON","CONT","CV","CTRL"):
                if key in pins and not seen[pins[key]] and any(
                    sig.get("name")==pins[key] and len(sig.findall("contactref"))==1 and sig.findall("wire")
                    for sig in doc["brd"].findall(".//signals/signal")):
                    reasons.add("unloaded timer control stub")
        if re.search(r"CRYSTAL|XTAL",model.upper()):
            ports={n for _,n in pairs if n and not _g(n)}
            if len(ports)!=2:
                continue
            caps={p:[(r,q) for r,(k,xy,q) in netlist.items()
                     if k=="C" and p in xy and any(_g(t) for t in xy)] for p in sorted(ports)}
            if all(len(a)==1 for a in caps.values()):
                (r,x),(s,y)=[z[0] for z in caps.values()]
                if x==y and 0<x<=100:
                    balanced.update([r,s])
                elif max(x,y)>5*min(x,y):
                    reasons.add("oscillator load mismatch")
            elif sum(map(len,caps.values()))==1:
                reasons.add("single oscillator load")
    return reasons,balanced


def inspect(before,after):
    devices,netlist,faults,doc=parse(after)
    old_devices,prev,prior_faults,old=parse(before)
    veto,balanced=constraints(devices,netlist,doc)
    if faults-prior_faults:
        veto.add("new unverifiable passive")
    a,z,_=b._objects(old)
    x,y,_=b._objects(doc)
    if not (a.keys()<=x.keys() and z.keys()<=y.keys() and x.keys()-a.keys()==y.keys()-z.keys()):
        veto.add("inventory drift")
    inferred=[]
    for r,(kind,pair,q) in netlist.items():
        def known(objects):
            mark=rated(objects[r].get("value",""),kind) if r in objects else None
            return bool(mark and float(mark[0])==q)
        if not known(a) and not known(z):
            inferred.append(r)
            if kind=="C" and r not in balanced:
                veto.add("unresolved capacitor alternatives")
        if r in prev and prev[r][1]!=pair:
            veto.add("unexpected rewire")
    if len(inferred)>1:
        veto.add("multiple inferred nominals")
    frequencies=(1000,1000000)
    response=[sweep(netlist,hz) for hz in frequencies]
    tested=set.intersection(*(set(t) for t in response))
    weak=[]
    for r in sorted(tested):
        if all(t[r][1]>.98*t[r][0] for t in response):
            weak.append(r)
    if set(inferred)-tested:
        veto.add("unmeasured reconstruction")
    if set(inferred)&set(weak):
        veto.add("indistinguishable in network")
    # A wide rail bank and an independently inferred value together leave the
    # design target underdetermined. Do not reject an ordinary contact repair.
    rails=defaultdict(list)
    for k,pair,q in netlist.values():
        if k=="C" and any(_supply(n) for n in pair) and any(_g(n) for n in pair):
            rails[pair].append(q)
    if inferred and any(max(v)>=10*min(v) for v in rails.values()):
        veto.add("mixed bank with inferred nominal")
    return dict(passives=len(netlist)+len(faults),usable=len(netlist),measured=len(tested),
                scenarios=6*len(tested),skipped=len(faults),weak=len(weak),inferred=sorted(inferred),
                balanced=sorted(balanced),veto=sorted(veto),
                response={r:[[float("%.8g"%v) for v in t[r]] for t in response] for r in sorted(tested)})
