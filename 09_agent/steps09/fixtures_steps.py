"""Fixed synthetic circuits and independent scenario labels. Never imported by inference."""
import hashlib
import json
from pathlib import Path
import random

ROOT = Path(__file__).resolve().parent
# Devices, SCL/SDA fan-out, rail, SCL/SDA resistor(s), capacitor(s), decoupling truth.
# R codes map to rated values and intended class. G means ground, P the device rail.
R = {
    "none": ([], "missing_pullup"),
    "ok": ([("4.7k","P")], "compliant:pullup_present"),
    "min": ([("1k","P")], "compliant:pullup_present"),
    "max": ([("10k","P")], "compliant:pullup_present"),
    "low": ([("470","P")], "bad_resistor"),
    "high": ([("22k","P")], "bad_resistor"),
    "down": ([("4.7k","G")], "bad_resistor"),
    "pair": ([("4.7k","P"),("10k","P")], "compliant:pullup_present"),
    "mix": ([("2.2k","P"),("22k","P")], "bad_resistor"),
}
SCENARIOS = [
    (4,2,3,"VDD","none","ok",[],False),
    (5,4,3,"3V3","ok","low",["100nF"],True),
    (5,3,5,"VCC","high","none",["10uF"],False),
    (4,4,2,"VDDIO","min","max",["10nF"],True),
    (6,3,4,"VDD","down","ok",["1nF","10uF"],False),
    (5,2,5,"VCC","none","none",["1uF"],True),
    (6,5,6,"3V3","ok","pair",[],False),
    (4,3,3,"VDDIO","mix","none",["100nF","10uF"],True),
    (5,5,4,"VDD","ok","down",["1nF"],False),
    (6,4,4,"VCC","low","ok",["47nF"],True),
    (5,4,2,"3V3","none","high",["4.7uF","2.2uF"],False),
    (6,6,3,"VDDIO","pair","min",["1nF","220nF"],True),
]


def encode(data):
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2)+"\n").encode()


def cases():
    rng = random.Random(2212097)
    refs = iter(rng.sample(range(101, 990), 240))
    boards = {}
    for index, (n, a, b, rail, left, right, caps, good) in enumerate(SCENARIOS, 1):
        label = f"s{index:02d}"
        parts, nets, key = [], {}, []
        lines = ["SCL"+str(60+index), "SDA"+str(60+index)]
        eligible = {x:[] for x in lines+[rail]}

        def add(kind, name, package, pin_list, value=None):
            ref = kind + str(next(refs))
            pins = []
            for (signal, net), number in zip(pin_list, rng.sample(range(1, 17 if kind=="U" else 3), len(pin_list))):
                at = ref+"."+str(number)
                nets.setdefault(net, []).append(at)
                if kind == "U" and net in eligible:
                    eligible[net].append(at)
                pins.append(dict(pinNumber=str(number), pinName=signal or str(number), net=net))
            parts.append(dict(designator=ref, name=name, footprint=package, value=value, pins=pins))

        for j in range(n):
            pins = [("VDD",rail), ("GND","GND")]
            if j < a:
                pins.append(("SCL",lines[0]))
            if j >= n-b:
                pins.append(("SDA",lines[1]))
            add("U","LOGIC","QFN",pins)
        for net, code in zip(lines, (left, right)):
            resistors, verdict = R[code]
            for value, end in resistors:
                add("R","RES","R0603",[(None,net),(None,rail if end=="P" else "GND")],value)
            key.append(dict(task="bus", net=net, allowed=sorted(eligible[net]), verdict=verdict,
                            count=["0","1","2+"][len(resistors)]))
        for value in caps:
            add("C","MLCC","C0603",[(None,rail),(None,"GND")],value)
        key.append(dict(task="power", net=rail, allowed=sorted(eligible[rail]),
                        verdict="BYPASS_PRESENT" if good else "missing_decoupling",
                        count=["0","1","2+"][len(caps)]))
        rng.shuffle(parts)
        board = dict(schemaVersion=1, components=parts,
                     nets=[dict(net=k,pins=sorted(v)) for k,v in sorted(nets.items())])
        boards[label] = board, key
    return boards


def shape(board):
    """Incidence fingerprint independent of ref/pin/net names, values and NC pins."""
    edges = {"net:"+n["net"]:[] for n in board["nets"]}
    colors = dict.fromkeys(edges, "net")
    for part in board["components"]:
        ref = part["designator"]
        colors[ref] = ref[0]
        edges[ref] = ["net:"+p["net"] for p in part["pins"] if p["net"]]
        for net in edges[ref]:
            edges[net].append(ref)
    def digest(x):
        return hashlib.sha256(encode(x)).hexdigest()
    for _ in range(6):
        colors = {k:digest((colors[k],sorted(colors[n] for n in neighbors))) for k,neighbors in edges.items()}
    return digest(sorted(colors.values()))
