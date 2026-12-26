"""Allowlist the current editor geometry before sending JSON to an isolated solver."""
import json
from pathlib import Path
import re
import subprocess
import sys


def xy(row):
    return [row["x"],row["y"]]


def geometry(component, rows):
    return dict(rotation=component["rotation"],
                offsets=[[p["x"]-component["x"],p["y"]-component["y"]] for p in rows])


def project(state):
    schematic,board=state["sch"],state["pcb"]
    symbols=schematic["components"]
    components=board["components"]
    numbers={}
    for p in schematic["netlist"]["rows"]:
        numbers.setdefault((p["designator"],str(p["pinNumber"])),set()).add(p.get("net"))
    def signal(ref, pin):
        values=numbers.get((ref,str(pin)),set())
        return next(iter(values)) if len(values)==1 else None

    pins=[]
    templates=[]
    owners=sorted([c["primitiveId"] for c in components],key=len,reverse=True)
    def owner(p):
        return p.get("componentId") or next((k for k in owners if p["primitiveId"].startswith(k)),None)
    for symbol in symbols:
        ref=symbol.get("designator") or ""
        for p in symbol["pins"]:
            pins.append([*xy(p),signal(ref,p["pinNumber"])])
        if not re.fullmatch(r"[RC][1-9][0-9]*",ref) or len(symbol["pins"])!=2 or symbol["mirror"]:
            continue
        matches=[p for p in components if p["designator"]==ref]
        if len(matches)!=1:
            continue
        c=matches[0]
        if (not all(symbol.get(k) for k in ("value","componentName","footprint"))
                or c["footprint"]!=symbol["footprint"]):
            continue
        sc={str(p["pinNumber"]):p for p in symbol["pins"]}
        pads={str(p["padNumber"]):p for p in board["pads"]
              if owner(p)==c["primitiveId"] and p["layer"]==12}
        ordered=sorted(sc)
        if len(sc)!=2 or sorted(pads)!=ordered or len({p["shape"] for p in pads.values()})!=1:
            continue
        nets=[signal(ref,n) for n in ordered]
        if len(set(nets))!=2 or not all(nets) or nets!=[pads[k]["net"] for k in ordered]:
            continue
        templates.append(dict(ref=ref,family=ref[0],part=symbol["componentName"],value=symbol["value"],
            footprint=symbol["footprint"],numbers=ordered,nets=nets,layer=c["layer"],
            symbol=geometry(symbol,[sc[k] for k in ordered]),land=geometry(c,[pads[k] for k in ordered])))
    return dict(symbols=sorted(s.get("designator") or "" for s in symbols),
        footprints=sorted(s.get("designator") or "" for s in components),
        templates=sorted(templates,key=lambda p:p["ref"]),pins=pins,
        occupied=[xy(p) for p in schematic["netFlags"]],
        padViaCenters=[xy(p) for p in board["pads"]+board["vias"]],
        wires=[dict(net=p["net"],line=p["line"]) for p in schematic["wires"]],
        tracks=[dict(net=p["net"],a=[p["startX"],p["startY"]],b=[p["endX"],p["endY"]])
                for p in board["lines"]])


def decide(view):
    process=subprocess.run([sys.executable,"-B","-I","-S",str(Path(__file__).with_name("present_only.py"))],
        input=json.dumps(view,allow_nan=False).encode(),stdout=subprocess.PIPE,check=True,timeout=30)
    return json.loads(process.stdout)
