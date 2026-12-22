"""Fresh complete passive assemblies, with private injection keys and a separate analytical check."""
from copy import deepcopy
from itertools import product
import random
import math


def item(kind,value,package,cost=1,stock=12,tol=.01):
    return dict(kind=kind,value=value,package=package,cost=cost,stock=stock,tol=tol)


def cases():
    rng = random.Random(7520434)
    plan = list(product(range(1,6),range(1,4),range(1,3)))
    rng.shuffle(plan)
    result = {}
    for i,(nd,nc,nf) in enumerate(plan):
        seq = iter(rng.sample(range(100,999),200))
        parts,checks,loads,roles = {},{},{},{}
        stock = {}
        for k,package,values in [("R","0603",[1000,2200,3300,4700,5100,6800,10000,22000,47000]),
                                 ("C","0603",[1e-9,1e-8,4.7e-8,1e-7,2.2e-7,1e-6]),
                                 ("R","1206",[.1,.22,.47,1,2.2,4.7])]:
            for j,value in enumerate(values):
                stock[k+package+"-"+str(j)] = item(k,value,package,1+j%3,10+j,.05 if k=="C" else .01)
        stock["spare"] = item("R",4700,"0603",5,1)
        stock["unavailable"] = item("R",5000,"0603",0,0)

        def add(kind,a,b,value,pkg="0603"):
            ref = kind+str(next(seq))
            parts[ref] = dict(kind=kind,nodes=rng.sample([a,b],2),value=value,
                              package=pkg,tol=.05 if kind=="C" else .01)
            return ref

        for mode,count in [("divider",nd),("filter",nc),("feed",nf)]:
            for _ in range(count):
                net = "N"+str(next(seq))
                if mode=="divider":
                    a,b = rng.choice([(4700,5100),(10000,4700),(2200,3300),(6800,10000)])
                    high,low = add("R","VIN",net,a),add("R",net,"GND",b)
                    level = 5*b/(a+b)
                    checks[net] = dict(mode="volts",node=net,min=level*.95,max=level*1.05)
                    roles[net] = [mode,high,low]
                elif mode=="filter":
                    a,b = rng.choice([(2200,1e-7),(10000,1e-8),(4700,4.7e-8)])
                    r,c = add("R","VIN",net,a),add("C",net,"GND",b)
                    checks[net] = dict(mode="gain",node=net,input="VIN",hz=1/(2*math.pi*a*b),min=.65,max=.77)
                    roles[net] = [mode,r,c]
                else:
                    r = add("R","VIN",net,rng.choice([.22,.47]),"1206")
                    loads[net] = rng.choice([.2,.25,.3])
                    checks[net] = dict(mode="headroom",node=net,regulated=4.5,dropout=.25,min=0,max=.4)
                    roles[net] = [mode,r]
        # Some boards have one protected component. Its identity is fixed before selection of faults.
        if i%4==2:
            parts[rng.choice(list(parts))]["locked"] = True
        faults = {}
        for net in rng.sample(list(checks),i%3):
            mode,*refs = roles[net]
            ref = rng.choice(refs)
            part = parts[ref]
            faults[ref] = net
            part["value"] = 4.7 if mode=="feed" else 1e-6 if part["kind"]=="C" else rng.choice([1000,47000])
        b = dict(parts=parts,rails={"VIN":5,"GND":0},loads=loads,checks=checks,stock=stock)
        result[f"b{i+1:02d}"] = b,dict(faults=faults,roles=roles)
    return result


def oracle(b,key):
    errors = set()
    for net,(kind,*refs) in key["roles"].items():
        q = b["checks"][net]
        for signs in product([-1,1],repeat=len(refs)):
            vals = [b["parts"][r]["value"]*(1+s*b["parts"][r]["tol"]) for r,s in zip(refs,signs)]
            if kind=="divider":
                y = 5*vals[1]/sum(vals)
            elif kind=="filter":
                y = 1/math.hypot(1,2*math.pi*q["hz"]*math.prod(vals))
            else:
                y = 5-b["loads"][net]*vals[0]-4.75
            if not q["min"]<=y<=q["max"]:
                errors.add(net)
    return errors
