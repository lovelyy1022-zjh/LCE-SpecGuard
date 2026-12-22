"""Local, label-free diagnosis of interchangeable channels on a shared supply."""
from random import Random
from collections import Counter
from copy import deepcopy
from power import check,solve
from cosim import start

DEVICES=("Q2n3904","Qmmbt3904lt1g")
CLAMPS=("D1n5819","Dmbr0520lt1")


def simulate(rows,cards):
    lines=start(cards)
    lines.extend(["Vs in 0 3.3","Rs in t .65","Ls t supply 10n","C0 supply 0 47n"])
    obs=[("supply",t) for t in (2,3.1,5,7.1,12)]
    for i,x in enumerate(rows):
        check(x["q"] in DEVICES and x["d"] in CLAMPS and x["r"] in (47,100,220,470,1000,4700),"bank")
        check(x["nf"] in (0,1,10,47,100,220,470,1000,2200,4700),"bank capacitance")
        a,b,c=f"v{i}",f"b{i}",f"o{i}"
        lines.extend([f"Rf{i} supply {a} .12",f"Rb{i} phi {b} 2200",f"Q{i} {c} {b} 0 "+x["q"],
                      f"Rc{i} {a} {c} "+str(x['r']),f"Co{i} {c} 0 50p"])
        if x["nf"]:
            lines.extend([f"Re{i} {a} e{i} .05",f"Ce{i} e{i} 0 {x['nf']}n"])
        pins=f"{a} {c}" if x["reverse"] else f"{c} {a}"
        lines.append(f"D{i} {pins} "+x["d"])
        obs.extend([(c,2.5),(c,6.8),(c,12)])
    y=solve(tuple(lines),tuple(obs))
    violations=[]
    for i in range(len(rows)):
        hi,low,up=[y["m"+str(5+i*3+j)] for j in range(3)]
        if min(hi,up)<2.5 or low>.45:
            violations.append(i)
    return dict(deck=y["deck"],bad=violations,rail=[y[f"m{j}"] for j in range(5)])


def diagnose(rows,cards):
    sim=simulate(rows,cards)
    result=deepcopy(rows)
    findings=[]
    for key in ("nf","r","reverse"):
        v,n=Counter(x[key] for x in rows).most_common(1)[0]
        if n*2<=len(rows):
            continue
        for i,x in enumerate(rows):
            if x[key]==v:
                continue
            # Do not flatten healthy engineering variants within the usual range.
            if key=="nf" and x[key]>=47 or key=="r" and x[key]<=1000:
                continue
            result[i][key]=v
            findings.append(f"{i}/{key}")
    after=simulate(result,cards)
    return dict(sites=sorted(findings),before=sim,after=after,rows=rows if after["bad"] else result)


def samples():
    rng=Random(7159203)
    seen=set()
    while len(seen)<48:
        count=rng.randint(4,7)
        row=dict(q=rng.choice(DEVICES),d=rng.choice(CLAMPS),nf=rng.choice([100,220,470,1000,2200]),
                 r=rng.choice([100,220,470]),reverse=False)
        clean=[row.copy() for _ in range(count)]
        if rng.random()<.4:
            clean[-1]["nf"]=rng.choice([47,4700])
        k=str(clean)
        if k in seen:
            continue
        index=len(seen)
        seen.add(k)
        work=deepcopy(clean)
        sites=[]
        for j in rng.sample(range(count),index%3):
            field=rng.choice(["nf","nf","r","reverse"])
            work[j][field]=rng.choice([0,1,10]) if field=="nf" else (4700 if field=="r" else True)
            sites.append(f"{j}/{field}")
        yield work,dict(sites=sorted(sites),clean=clean)
