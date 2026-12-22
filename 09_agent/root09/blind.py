"""Topology-only assignment, hidden injection keys and an interval oracle."""
import random
from itertools import product
from math import pi
from copy import deepcopy
from root_engine import need,item


def bind(raw):
    """Port specifications are indexed by measurement net. No known fault sites."""
    b=deepcopy(raw)
    blocks={}
    for net,q in b.pop("ports").items():
        members=[]
        for ref,p in b["parts"].items():
            if net in p["nodes"]:
                a,c=p["nodes"]
                need(a!=c,"short")
                members.append((c if net==a else a,ref))
        ends=dict(members)
        need(len(members)==len(ends) and set(ends)==set(q["terminals"]),"unexpected topology")
        blocks[net]=dict(mode=q["mode"],drive=q["drive"],limits=q["limits"],
                         refs=[ends[t] for t in q["terminals"]])
    b["blocks"]=blocks
    return b


def cases():
    rng=random.Random(3320811)
    sizes=list(product(range(1,4),range(1,4),range(1,3),range(1,3)))
    rng.shuffle(sizes)
    stock={}
    for kind,values in [("R",[680,1000,1500,2200,3300,4700,6800,10000,15000,22000,33000,47000,68000]),
                        ("C",[1e-9,4.7e-9,1e-8,2.2e-8,4.7e-8,1e-7,2.2e-7,4.7e-7,1e-6])]:
        for j,v in enumerate(values):
            stock[kind+str(j)]=item(kind,v,"0603",1+j%3,4+j%6,.01 if kind=="R" else .05)
    for i,counts in enumerate(sizes):
        parts,ports,truth={},{},{}
        ids=iter(rng.sample(range(100,990),100))
        for mode,count in zip(("divider","filter","feedback","sink"),counts):
            for _ in range(count):
                net="N"+str(next(ids))
                a=rng.choice([1500,3300,6800,10000,22000])
                b=rng.choice([2200,4700,10000,15000])
                terminals=["VIN","GND"]
                if mode=="divider":
                    drive=5
                    targets=[5/(1+a/b),5/(a+b)]
                elif mode=="filter":
                    b=rng.choice([1e-8,4.7e-8,1e-7,2.2e-7])
                    drive=1
                    targets=[.5/pi/a/b,1/a]
                elif mode=="feedback":
                    drive=.8
                    terminals[0]="OUT"+str(next(ids))
                    targets=[.8+.8*a/b,.8/b]
                else:
                    drive=2.9
                    terminals=["LED"]
                    targets=[2.9/a]
                limits=[[x*.89,x*1.11] for x in targets]
                ports[net]=dict(mode=mode,drive=drive,limits=limits,terminals=terminals)
                refs=[]
                for j,t in enumerate(terminals):
                    kind="C" if mode=="filter" and j==1 else "R"
                    ref=kind+str(next(ids))
                    refs.append(ref)
                    parts[ref]=dict(kind=kind,package="0603",nodes=rng.sample([t,net],2),
                                    value=(a,b)[j],tol=.05 if kind=="C" else .01,
                                    locked=rng.random()<.08)
                truth[net]=refs
        key=dict(roles=truth,original=deepcopy(parts),faults={})
        if i%3==2 and i%2==0:
            n=rng.choice([k for k,q in ports.items() if q["mode"]=="filter"])
            for r,f in zip(truth[n],(10,.1)):
                key["faults"][r]=n
                parts[r]["value"]*=f
        else:
            for n in rng.sample(list(ports),i%3):
                r=rng.choice(truth[n])
                key["faults"][r]=n
                parts[r]["value"]*=rng.choice([.1,.5,2,10])
        yield f"h{i+1:02d}",dict(parts=parts,ports=ports,stock=stock),key


def oracle(raw,key):
    bad=set()
    for n,refs in key["roles"].items():
        q=raw["ports"][n]
        for signs in product((-1,1),repeat=len(refs)):
            x=[raw["parts"][r]["value"]*(1+s*raw["parts"][r]["tol"]) for r,s in zip(refs,signs)]
            if q["mode"]=="filter":
                readings=[.5/pi/x[0]/x[1],1/x[0]]
            elif q["mode"]=="feedback":
                current=.8/x[1]
                readings=[.8+x[0]*current,current]
            elif q["mode"]=="divider":
                current=5/sum(x)
                readings=[current*x[1],current]
            else:
                readings=[2.9/x[0]]
            if any(not l<=v<=h for v,(l,h) in zip(readings,q["limits"])):
                bad.add(n)
    return bad
