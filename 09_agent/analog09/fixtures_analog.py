"""Synthetic design requirements and analytical oracle. Independent of the nodal solver."""
from copy import deepcopy
import math
import random

FAMILIES = ("divider","filter","feed","headroom","loss")


def truth(case,key):
    # Series string, and either two parallel loads, an RC output, or ideal current sink.
    parts = case["parts"]
    family = key["family"]
    q = case["checks"]["spec"]
    vin = case["rails"][key["source"]]
    def v(ref,sign):
        return parts[ref]["value"]*(1+sign*parts[ref]["tol"])
    def bound(sign):
        r = sum(v(ref,sign) for ref in key["series"])
        if family=="divider":
            g = sum(1/v(ref,-sign) for ref in key["shunts"])
            return vin/(1+r*g)
        if family=="filter":
            c = sum(v(ref,sign) for ref in key["shunts"])
            return 1/math.hypot(1,2*math.pi*q["hz"]*r*c)
        current = next(iter(case["loads"].values()))
        if family=="loss":
            return current**2*v(q["resistor"],sign)
        return vin-current*r-q.get("regulated",0)-q.get("dropout",0)
    values = [bound(i) for i in (0,-1,1)]
    return dict(nominal=values[0],low=min(values),high=max(values),
                state="fault" if min(values)<q["min"] or max(values)>q["max"] else "pass")


def build():
    rng = random.Random(5082061)
    order = [(family,n) for family in FAMILIES for n in range(1,7)]
    rng.shuffle(order)
    result = {}
    for i,(family,n) in enumerate(order,1):
        ids = iter(rng.sample(range(120,998),100))
        parts,series,shunts = {},[],[]
        source = "VIN"+str(next(ids))
        def add(kind,a,b,value,tol=0):
            ref = kind+str(next(ids))
            parts[ref] = dict(kind=kind,nodes=[a,b],value=value,tol=tol)
            return ref
        net = source
        target = rng.randrange(n)
        resistance = dict(divider=10000,filter=1000,feed=0.47,headroom=1.2,loss=0.33)[family]
        for j in range(n):
            end = "N"+str(next(ids))
            value = resistance if j==target else resistance*rng.choice([0.1,0.22,0.33,0.47])
            series.append(add("R",net,end,value,0.01))
            net = end
        actuator = series[target]
        loads = {}
        vin = rng.choice([4.8,5.0,5.2])
        q = dict(mode="volts",node=net,min=0,max=10)
        if family=="divider":
            shunts.append(add("R",net,"GND",rng.choice([8200,10000,12000]),0.01))
            shunts.append(add("R",net,"GND",rng.choice([47000,68000,100000]),0.02))
        elif family=="filter":
            vin = 1.0
            shunts.append(add("C",net,"GND",1e-7,0.05))
            shunts.append(add("C",net,"GND",1e-8,0.05))
            q.update(mode="gain",input=source,hz=rng.choice([800,1000,1500]))
            if n%2:
                actuator = shunts[0]
        else:
            current = rng.choice([0.2,0.25,0.3])
            loads[net] = current
            if family=="loss":
                current = rng.choice([0.45,0.5,0.6])
                loads[net] = current
                add("C",net,"GND",1e-6)
                q = dict(mode="watts",resistor=actuator,min=0,max=1)
            if family=="headroom":
                add("C",net,"GND",1e-6)
                add("C",source,"GND",4.7e-6)
                q.update(mode="headroom",regulated=3.3,dropout=0.35)
        data = dict(parts=parts,rails={"GND":0,source:vin},loads=loads,checks={"spec":q})
        key = dict(family=family,series=series,shunts=shunts,source=source)
        nominal = truth(data,key)["nominal"]
        # Two-sided design windows for passive ratios, single-sided limits for power checks.
        if family in ("divider","filter"):
            q.update(min=round(nominal*0.91,6),max=round(nominal*1.09,6))
        elif family=="loss":
            q.update(min=0,max=round(nominal*1.25,6))
        elif family=="feed":
            q.update(min=round(nominal-0.035,6),max=vin)
        else:
            q.update(min=0,max=vin)
        base = parts[actuator]["value"]
        # Include tolerance-only violations and upper/lower value errors.
        factor = (0.25 if family in ("divider","filter") and n in (2,4) else
                  10 if family=="headroom" else 4)
        if n==5 and family!="headroom":
            edge = deepcopy(data)
            edge["parts"][actuator]["value"] = base*factor
            levels = truth(edge,key)
            if family=="loss":
                q["max"] = (levels["nominal"]+levels["high"])/2
            else:
                q["min"] = (levels["nominal"]+levels["low"])/2
        data["allow"] = {} if n==6 else {actuator:sorted({base*factor,base,base*4,base*10})}
        defect_first = rng.choice((True,False))
        for side in (0,1):
            test = deepcopy(data)
            if side==int(not defect_first):
                test["parts"][actuator]["value"] = base*factor
            name = f"a{i:02d}"+"ab"[side]
            result[name] = test,deepcopy(key)
    return result


def snapshot(case):
    nets = {}
    components = []
    for ref,p in case["parts"].items():
        pins = []
        for i,node in enumerate(p["nodes"],1):
            nets.setdefault(node,[]).append(f"{ref}.{i}")
            pins.append(dict(pinNumber=str(i),pinName=str(i),net=node))
        components.append(dict(designator=ref,name=p["kind"],footprint="0603",pins=pins,value=str(p["value"])))
    return dict(schemaVersion=1,components=components,nets=[dict(net=k,pins=v) for k,v in nets.items()])
