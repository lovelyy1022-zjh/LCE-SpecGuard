"""Paired fixtures. One physical pin changes. No inference code used to label states."""
from collections import defaultdict
from copy import deepcopy
import random
from logic_graph import BME, TP, AHC, HCT, HC, LVC, TIMER, require
from catalog_scale import ROLES, encode
from catalog09 import TIMER_PINS

VALUES = {"address":["0x76","0x77"],"out":["low","high"],"ce":["disabled","enabled"]}


def generate(pilot=False):
    rng = random.Random(5214207 if pilot else 99482136)
    cases = {}
    plan = [(task,variant) for task in VALUES for variant in range(8)]
    rng.shuffle(plan)
    for i,(task,v) in enumerate(plan):
        ids = iter(rng.sample(range(1000,9999),200))
        parts = []
        def add(prefix,name,pkg,nets,labels=("1","2"),value=None):
            ref = prefix+str(next(ids))
            pins = [dict(pinNumber=str(j),pinName=role,net=wire)
                    for j,(role,wire) in enumerate(zip(labels,nets,strict=True),1)]
            parts.append(dict(designator=ref,name=name,footprint=pkg,value=value,pins=pins))
            return ref
        def line():
            return "W"+str(next(ids))
        def passive(net,to,value):
            prefix = "R" if value.endswith("k") else "C"
            add(prefix,"RES" if prefix=="R" else "MLCC",prefix+"0402",[net,to],value=value)

        # The truth table below fixes both outputs before any stage is placed.
        changed = []
        initial = bool(rng.randrange(2))
        common = v<4
        rail = "3V3" if task=="address" else "5V"
        depth = (0 if common and task=="out" else v if common else v-3)
        wire = rail if initial else "GND"
        for stage in range(depth):
            pn = AHC
            if not common:
                pn = ([HC,LVC] if task=="address" else [HCT,HC])[(stage+v)%2]
            output = line()
            channel = rng.randrange(6)
            source,dest = [(1,2),(3,4),(5,6),(9,8),(11,10),(13,12)][channel]
            wires = ["GND" if role.endswith("A") or role=="GND" else None for role in ROLES[AHC]]
            wires[13],wires[source-1],wires[dest-1] = rail,wire,output
            ref = add("U",pn,"SOIC-14",wires,ROLES[AHC])
            if stage==0:
                changed = [ref,str(source)]
            wire = output

        sda,scl = "SDA"+str(next(ids)),"SCL"+str(next(ids))
        sd = wire if task=="address" else rng.choice(["GND","3V3"])
        ce = wire if task=="ce" else rng.choice(["GND","5V"])
        reset = wire if task=="out" else "5V"
        sensor = add("U",BME,"LGA-8",["GND","3V3",sda,scl,sd,"3V3","GND","3V3"],ROLES[BME])
        prog = line()
        charger = add("U",TP,"MSOP-8",["GND",prog,"GND","5V","BAT",None,None,ce,"GND"],ROLES[TP]+["9"])
        passive(prog,"GND","2k")
        node,control,out = line(),line(),line()
        timer = add("U",TIMER,"SOIC-8",["GND",node,out,reset,control,node,None,"5V"],TIMER_PINS.values())
        high = task=="out" or rng.choice([False,True])
        sample = {timer:dict(control_mV=rng.randrange(2700,3400),node_mV=rng.randrange(550,990)
                             if high else rng.randrange(3750,4420))}
        role = {"address":sensor,"ce":charger,"out":timer}
        if not changed:
            changed = [role[task],{"address":"5","out":"4","ce":"8"}[task]]
        for _ in range(1+i%4):
            add("U","BUS_HOST","QFN",["3V3","GND",sda,scl],["VDD","GND","SDA","SCL"])
        for _ in range(1+i//4):
            add("U","PROBE","SOT-23",["5V","GND",out],["VDD","GND","IN"])
        passive(control,"GND","10nF")
        passive(node,"GND","1uF")
        if not pilot:
            passive(node,"5V","8.2k")
            passive("BAT","GND","4.7uF")
        rules = {}
        for net,missing in [(sda,i%2==0),(scl,i%4<2)]:
            if not missing:
                passive(net,"3V3","4.7k")
            rules[net] = "missing_pullup" if missing else "pass"
        for net,missing in [("3V3",i%3==0),("5V",i%3==1)]:
            if not missing:
                passive(net,"GND","100nF")
            rules[net] = "missing_decoupling" if missing else "pass"
        rng.shuffle(parts)
        truth = {"address":VALUES["address"][sd=="3V3"],"ce":VALUES["ce"][ce=="5V"],
                 "out":VALUES["out"][high]}
        target = VALUES[task][bool(v%2)]
        # Direct and even chains follow the strap. Odd chains swap its states.
        answers = VALUES[task][::1 if depth in (0,2,4) else -1]
        for side in range(2):
            parts2 = deepcopy(parts)
            edited = next(p for p in parts2 if p["designator"]==changed[0])
            edited["pins"][int(changed[1])-1]["net"] = rail if initial^bool(side) else "GND"
            nets = defaultdict(list)
            for part in parts2:
                for pin in part["pins"]:
                    if pin["net"]:
                        nets[pin["net"]].append(part["designator"]+"."+pin["pinNumber"])
            board = dict(schemaVersion=1,components=parts2,
                         nets=[dict(net=k,pins=sorted(p)) for k,p in sorted(nets.items())])
            key = f"g{i+1:02d}"+("a" if not side else "b")
            scenario = dict(task=task,ref=role[task],samples=sample)
            truth[task] = answers[initial^bool(side)]
            label = dict(expected={role[k]:value for k,value in truth.items()},target=target,
                         rules=rules,edited=".".join(changed),scope="shared" if common else "extended")
            cases[key] = board,scenario,label
    return cases
