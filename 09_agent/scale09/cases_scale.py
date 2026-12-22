"""Fresh circuit fragments. Targets are system requirements, never sent to inference."""
import random
from catalog_scale import BME, TP, AHC, TIMER, ROLES
from catalog09 import TIMER_PINS


def cases():
    rng = random.Random(364351)
    result = {}
    plan = list(range(16))
    rng.shuffle(plan)
    for i, row in enumerate(plan):
        a,b,c,d = [bool(row & mask) for mask in (1,2,4,8)]
        refs = iter(rng.sample(range(100,999),80))
        parts, nets = [], {}
        def add(kind, name, pkg, wires, roles=("1","2"), value=None):
            ref = kind + str(next(refs))
            pins = []
            for j,(role,net) in enumerate(zip(roles,wires,strict=True),1):
                pins.append(dict(pinNumber=str(j),pinName=role,net=net))
                if net:
                    nets.setdefault(net,[]).append(ref+"."+str(j))
            parts.append(dict(designator=ref,name=name,value=value,footprint=pkg,pins=pins))
            return ref

        def strap(rail, high, depth):
            wire = rail if high ^ bool(depth%2) else "GND"
            if not depth:
                return wire
            pairs = []
            for _ in range(depth):
                output = "L"+str(next(refs))
                pairs.extend([wire,output])
                wire = output
            add("U",AHC,"SOIC-14",pairs+["GND",None]*(3-depth)+["GND"]+
                [None,"GND"]*3+[rail],ROLES[AHC])
            return wire

        sda,scl = "SDA"+str(next(refs)),"SCL"+str(next(refs))
        sdo = strap("3V3", a, (row+1)%3)
        ce = strap("5V", c, (row//3+2)%3)
        add("U",BME,"LGA-8",["GND","3V3",sda,scl,sdo,"3V3","GND","3V3"],ROLES[BME])
        add("U",TP,"MSOP-8",["GND","PROG","GND","5V","BAT",None,None,ce,"GND"],ROLES[TP]+["9"])
        add("R","RES","R0603",["PROG","GND"],value="2k")
        timing = "T"+str(next(refs))
        timer = add("U",TIMER,"SOIC-8",["GND",timing,"OUT","GND" if not b and d else "5V",
                    "CONT",timing,None,"5V"],TIMER_PINS.values())
        ctrl = rng.randrange(2600,3400,10)
        sample = rng.randrange(400,1050,10) if b or d else rng.randrange(3700,4350,10)
        for _ in range(1+row%4):
            add("U","HOST","QFN",["3V3","GND",sda,scl],["VDD","GND","SDA","SCL"])
        # Vary bus branches, power bypass and number of downstream monitor loads.
        for _ in range(1+row//4):
            add("U","MONITOR","SOT-23",["5V","GND","OUT"],["VDD","GND","IN"])
        for net in [sda,scl]:
            if net==scl or not (b^c):
                add("R","RES","R0603",[net,"3V3"],value="22k" if net==scl and a^d else "4.7k")
        for rail,missing in [("3V3",c^d),("5V",a^b)]:
            if not missing:
                add("C","MLCC","C0603",[rail,"GND"],value="100nF")
        rng.shuffle(parts)
        board = dict(schemaVersion=1,components=parts,
                     nets=[dict(net=k,pins=sorted(v)) for k,v in sorted(nets.items())])
        condition = {timer:dict(control_mV=ctrl,node_mV=sample)}
        pairs = {"address":["0x76","0x77"],"out":["low","high"],"ce":["disabled","enabled"]}
        expected = {k:pairs[k][x] for k,x in zip(pairs,[a,b,c])}
        required = {k:pairs[k][x] for k,x in zip(pairs,[a^d,b^a,c^b])}
        rules = {sda:"missing_pullup" if b^c else "pass",scl:"bad_resistor" if a^d else "pass",
                 "3V3":"missing_decoupling" if c^d else "pass","5V":"missing_decoupling" if a^b else "pass"}
        result[f"s{i+1:02d}"] = (board,condition,dict(expected=expected,required=required,rules=rules))
    return result
