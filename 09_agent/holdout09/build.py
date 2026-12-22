"""New synthetic electrical boards; labels specified here independently of the reviewer."""
import hashlib
import json
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
OK, LOW, UNKNOWN = "RATING_SUFFICIENT", "LOW_RATING", "RATING_UNKNOWN"
PARTS = {
    "A": ("CL10A106KP8NNNC", "10uF"),
    "B": ("CL10A106MQ8NNNC", "10uF"),
    "C": ("CL10B104KB8NNNC", "100nF"),
    "D": ("CL10B103KB8NNNC", "10nF"),
    "X": ("MLCC", "22uF"),
}
# Load returns and path truths, followed by (part, return, expected comparison).
# Return letters vary across boards. '-' is a floating terminal.
INPUTS = [
    ("5V",    "ggg", "mmm", []),
    ("VIN",   "gg",  "pp",  [("A","g",OK), ("B","g",LOW)]),
    ("VBUS",  "glg", "pmp", [("B","g",LOW)]),
    ("12V",   "gl",  "mp",  [("A","l",LOW), ("C","l",OK)]),
    ("VDD",   "gl",  "mm",  [("A","a",UNKNOWN)]),
    ("USB5V", "lg-", "mpu", [("C","g",OK), ("B","a",UNKNOWN)]),
    ("3V3",   "gll", "ppp", [("B","g",OK), ("D","l",OK)]),
    ("12V",   "ggg", "ppp", [("A","g",LOW), ("B","g",LOW), ("X","g",UNKNOWN)]),
    ("VIN",   "-gl", "upm", [("X","g",UNKNOWN)]),
    ("5V",    "gl",  "mm",  []),
    ("VBUS",  "g",   "m",   [("A","-",UNKNOWN), ("B","a",UNKNOWN)]),
    ("12V",   "glg", "mpm", [("B","l",LOW), ("D","a",UNKNOWN)]),
]
# Device count, last device bus participation, capacitors, decoupling, SCL and SDA.
# '+' good pull-up, '-' absent, '!' out of range.
BUSES = [
    (2, "both", [], False, "-", "-"),
    (3, "both", [("C",OK)], True, "+", "+"),
    (3, "clock", [("A",OK)], False, "-", "+"),
    (4, "data", [("D",OK),("A",OK)], True, "+", "-"),
    (2, "both", [("B",OK)], False, "!", "+"),
    (4, "both", [("C",OK)], True, "-", "!"),
    (3, "data", [], False, "+", "-"),
    (3, "clock", [("D",OK),("C",OK)], True, "-", "-"),
]


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def make_cases():
    rng = random.Random(122209)
    ids = iter(rng.sample(range(210, 990), 220))

    def part(kind, model, footprint, pins, value=None):
        ref = kind + str(next(ids))
        nums = rng.sample(range(1, 17), len(pins)) if kind == "U" else rng.sample(range(1, len(pins)+1), len(pins))
        terminals = [dict(pinNumber=str(n), pinName=name or str(n), net=net)
                     for n, (name, net) in zip(nums, pins)]
        parts.append(dict(designator=ref, name=model, footprint=footprint, value=value, pins=terminals))
        return [ref+"."+str(n) for n in nums]

    def capacitor(code, ret, verdict):
        model, value = PARTS[code]
        at, _ = part("C", model, "C0603", [(None, rail), (None, ret)], value)
        labels.append(dict(task="rating", net=rail, at=at, verdict=verdict))

    def pack():
        rng.shuffle(parts)
        nets = {}
        for c in parts:
            for pin in c["pins"]:
                if pin["net"]:
                    nets.setdefault(pin["net"], []).append(c["designator"]+"."+pin["pinNumber"])
        return dict(schemaVersion=1, components=parts,
                    nets=[dict(net=n, pins=sorted(ats)) for n, ats in sorted(nets.items())]), labels

    cases = []
    for i, (rail, grounds, outcomes, caps) in enumerate(INPUTS):
        parts, labels = [], []
        rt = {"g": "GND", "l": "RTN"+str(i+20), "a": "AUX"+str(i+30), "-": None}
        entry = [("P", rail), ("N", "GND")]
        if "l" in grounds:
            entry.append(("REF", rt["l"]))
        if any(ret == "a" for _, ret, _ in caps):
            entry.append(("AUX", rt["a"]))
        part("J", "HEADER", "HEADER", entry)
        for j, (g, status) in enumerate(zip(grounds, outcomes, strict=True)):
            pins = [(rng.choice(["VIN","VCC","VSYS"]), rail),
                    (rng.choice(["VSS","GND","PGND"]), rt[g]), ("EN", rail)]
            if j == 0 and i % 3 == 0:
                pins.append(("MODE", "GND"))
            at = part("U", "REG", "QFN", pins)[0]
            v, count = {"m": ("missing_input_capacitor","0"), "p": ("BYPASS_PRESENT","1+"),
                        "u": ("evidence_missing","?")}[status]
            labels.append(dict(task="input", net=rail, at=at, count=count, verdict=v))
        for code, g, verdict in caps:
            capacitor(code, rt[g], verdict)
        if i % 2 == 0:
            part("R", "RES", "R0603", [(None, rail), (None, "GND")], "47k")
        cases.append(pack())

    for i, (n, last, caps, dec, scl, sda) in enumerate(BUSES):
        parts, labels, power = [], [], []
        rail = ("3V3","VDDIO","VCC","VDD")[i % 4]
        buses = {"SCL": [], "SDA": []}
        for j in range(n):
            pins = [("VDD",rail), ("VSS","GND")]
            for bus in buses:
                if j == n-1 and last == {"SCL":"data", "SDA":"clock"}[bus]:
                    continue
                pins.append((bus, bus + str(i+11)))
            points = part("U", "LOGIC", "QFN", pins)
            power.append(points[0])
            for (bus, _), at in zip(pins[2:], points[2:], strict=True):
                buses[bus].append(at)
        for code, verdict in caps:
            capacitor(code, "GND", verdict)
        labels.append(dict(task="power", net=rail, allowed=power,
                           verdict="BYPASS_PRESENT" if dec else "missing_decoupling"))
        for line, state in zip(buses, [scl, sda]):
            net = line + str(i+11)
            if state != "-":
                part("R", "RES", "R0603", [(None, net), (None, rail)], "4.7k" if state == "+" else "22k")
            labels.append(dict(task="bus", net=net, allowed=buses[line], count="0" if state == "-" else "1",
                               verdict={"-":"missing_pullup","+":"compliant:pullup_present","!":"bad_resistor"}[state]))
        cases.append(pack())
    rng.shuffle(cases)
    return {f"b{i:02d}": pair for i, pair in enumerate(cases, 1)}


def generate():
    dest = HERE / "boards"
    dest.mkdir()
    keys = {}
    for name, (board, labels) in make_cases().items():
        raw = encode(board)
        (dest/(name+".json")).write_bytes(raw)
        keys[name] = dict(sha256=hashlib.sha256(raw).hexdigest(), labels=labels)
    with (HERE/"key.json").open("xb") as f:
        f.write(encode(keys))
    print("key", hashlib.sha256(encode(keys)).hexdigest())


if __name__ == "__main__":
    generate()
