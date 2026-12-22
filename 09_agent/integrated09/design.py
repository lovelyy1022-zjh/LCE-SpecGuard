"""Predeclared synthetic bench. No agent or model imports, no historical snapshots."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
A, B, C = "CL10A106KP8NNNC", "CL10A106MQ8NNNC", "0603X106K6R3NT"


def part(ref, model, footprint, pins, value=None):
    return dict(designator=ref, name=model, footprint=footprint, value=value,
                pins=[dict(pinNumber=str(num), pinName=name, net=net) for num,name,net in pins])


def pack(parts):
    nets = {}
    for c in parts:
        for p in c["pins"]:
            if p["net"]:
                nets.setdefault(p["net"], []).append(c["designator"]+"."+p["pinNumber"])
    return dict(schemaVersion=1, components=parts, nets=[dict(net=n,pins=v) for n,v in nets.items()])


def input_board(i, rail, returns, capacitors, expected):
    parts = [part(f"J{63+i}", "HEADER", "HEADER", [(2,"P",rail),(5,"N","GND")])]
    keys = []
    for j, (ret, result) in enumerate(zip(returns, expected, strict=True)):
        ref = f"U{31+7*i+3*j}"
        pin = 2 + (i+2*j)%5
        pins = [(pin,"VCC" if j else "VIN",rail),(8,"GND" if j else "VSS",ret),(9,"EN","GND")]
        if i%2:
            pins.append((11,"MODE",None))
        parts.append(part(ref, "CTRL", "QFN", pins))
        verdict, count = {"p":("BYPASS_PRESENT","1+"), "m":("missing_input_capacitor","0"),
                          "u":("evidence_missing","?")}[result]
        keys.append(dict(task="input",net=rail,at=f"{ref}.{pin}",verdict=verdict,count=count))
    for j, (model, ret, voltage) in enumerate(capacitors):
        ref = f"C{19+5*i+2*j}"
        num = 1+(i+j)%2
        parts.append(part(ref, model, "C0603", [(num,str(num),rail),(3-num,str(3-num),ret)],"10uF"))
        keys.append(dict(task="rating",net=rail,at=f"{ref}.{num}",verdict=voltage))
    return pack(parts), keys


def control(i, dec, pull):
    bus = ("SCL","SDA","I2C_SCL","I2C_SDA")[i]
    rail = "3V3"
    parts = []
    for j in range(2):
        pins = [(1,"VDD",rail),(4,"VSS","GND"),(6,bus,bus)]
        if i == j:
            pins.append((8,"NC",None))
        parts.append(part(f"U{180+5*i+j}","LOGIC","QFN",pins))
    keys = [dict(task="bus",net=bus,allowed=[p["designator"]+".6" for p in parts],
                 verdict="compliant:pullup_present" if pull else "missing_pullup",count="1" if pull else "0"),
            dict(task="power",net=rail,allowed=[p["designator"]+".1" for p in parts],
                 verdict="BYPASS_PRESENT" if dec else "missing_decoupling")]
    if dec:
        ref = f"C{170+i}"
        parts.append(part(ref,"MLCC","C0402",[(1,"1","GND"),(2,"2",rail)],"100nF"))
        keys.append(dict(task="rating",net=rail,at=ref+".2",verdict="RATING_UNKNOWN"))
    if pull:
        parts.append(part(f"R{140+i}","RES","R0603",[(1,"1",bus),(2,"2",rail)],"4.7k"))
    return pack(parts), keys


def generate():
    ok, low, unknown = "RATING_SUFFICIENT", "LOW_RATING", "RATING_UNKNOWN"
    # Manual expected labels, specified before first inference.
    cases = [
        input_board(0,"5V",["GND"],[], "m"),
        input_board(1,"VIN",["GND"],[(A,"GND",ok)], "p"),
        input_board(2,"VBUS",["GND"],[(B,"GND",low)], "p"),
        input_board(3,"USB5V",["GND","GND"],[(C,"GND",unknown)], "pp"),
        input_board(4,"5V",["GND","RTN4"],[(A,"GND",ok)], "pm"),
        input_board(5,"VIN",["SEC5","GND"],[(A,"GND",ok),(B,"SEC5",low)], "pp"),
        input_board(6,"VBUS",["GND"],[(B,"AUX6",unknown)], "m"),
        input_board(7,"3V3",[None,"GND"],[(B,"GND",ok)], "up"),
    ] + [control(i,d,r) for i,(d,r) in enumerate([(True,True),(False,False),(True,False),(False,True)])]
    target = HERE/"bench"
    target.mkdir()
    keys = {}
    for i, (data, labels) in enumerate(cases,1):
        key = f"h{i:02d}"
        raw = json.dumps(data, sort_keys=True, indent=2).encode()
        (target/(key+".json")).write_bytes(raw)
        keys[key] = dict(sha256=hashlib.sha256(raw).hexdigest(), labels=labels)
    # Save once. The runner receives only the one-way commitment.
    raw = json.dumps(keys,sort_keys=True,indent=2).encode()
    with (HERE/"sealed.json").open("xb") as fp:
        fp.write(raw)
    print("sealed", hashlib.sha256(raw).hexdigest())


if __name__ == "__main__":
    generate()
