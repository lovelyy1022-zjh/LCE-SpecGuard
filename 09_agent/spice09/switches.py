"""Independent switch banks, fault generation and blind candidate simulation."""
import random
import copy
from simulator import simulate,ok,check,digest,pack


def generate():
    rng=random.Random(991723)
    for i in range(60):
        stages={}
        for _ in range(2+i%7):
            name="N"+str(rng.randrange(1000000))
            stages[name]=dict(v=rng.choice([2.5,3.3,5]),r=rng.choice([2200,4700,10000]),
                c=rng.choice([47,82,120,150])*1e-12,gate="in",mos=True,
                anode="ground",shunt=None,locked=rng.random()<.08)
        check(len(stages)==2+i%7,"collision")
        key=dict(original=copy.deepcopy(stages),sites={})
        count=0 if i<12 else 1 if i<48 else 2
        for j,node in enumerate(rng.sample(list(stages),count)):
            role,value=[("gate",None),("mos",False),("anode","out"),("shunt",.2),
                        ("r",rng.choice([47,1e6])),("c",4.7e-9)][(i+j*3)%6]
            key["sites"][node]=role
            stages[node][role]=value
        yield f"s{i:02}",stages,key


def readout(x):
    check(x["gate"] in ("in",None) and x["anode"] in ("out","ground") and
          x["shunt"] in (.2,None) and type(x["mos"]) is bool,"unknown fixture")
    return simulate(x["v"],x["r"],x["c"],x["gate"]=="in",x["mos"],x["anode"]=="out",
                    x["shunt"] is not None,True)


def audit(board):
    results={}
    for name,x in board.items():
        y=readout(x)
        if ok(y,x["v"]):
            results[name]=dict(probe=y,state="pass")
            continue
        possible=[]
        for role,values in dict(gate=["in"],mos=[True],anode=["ground"],shunt=[None],
                                r=[2200,4700,10000],c=[47e-12,82e-12,120e-12,150e-12]).items():
            for v in values:
                if v==x[role]:
                    continue
                trial=readout(dict(x,**{role:v}))
                if ok(trial,x["v"]):
                    possible.append(dict(role=role,value=v,probe=trial))
        roles={p["role"] for p in possible}
        status="locked" if x["locked"] else "ambiguous" if len(roles)!=1 else "repair"
        results[name]=dict(probe=y,state=status,choices=possible)
        if status=="repair":
            # Prefer the lower steady supply current, then faster recovery.
            results[name]["pick"]=min(possible,key=lambda p:(abs(p["probe"]["supply"]),-p["probe"]["recover"]))
    return results


def solve_switch(board):
    report=audit(board)
    bad={k:x for k,x in report.items() if x["state"]!="pass"}
    after=copy.deepcopy(board)
    if bad and all(v["state"]=="repair" for v in bad.values()):
        for n,v in bad.items():
            choice=v["pick"]
            after[n][choice["role"]]=choice["value"]
    return report,after


def grade_switch(before,after,report,key):
    expected=key["sites"]
    changes={(n,k) for n in before for k in before[n] if before[n][k]!=after[n][k]}
    alerts={k for k,x in report.items() if x["state"]!="pass"}
    passed=all(ok(readout(x),x["v"]) for x in after.values())
    strict=bool(expected) and alerts==set(expected) and changes==set(expected.items()) and passed
    return dict(positive=bool(expected),correct=bool(expected)==bool(alerts),
        detected=bool(alerts.intersection(expected)),sites=len(expected),hits=len(alerts.intersection(expected)),
        edited=bool(changes),extra=len(changes-set(expected.items())),strict=strict,
        exact=strict and after==key["original"],alarms=sorted(alerts),
        kind="clean" if not expected else "double" if len(expected)>1 else next(iter(expected.values())))
