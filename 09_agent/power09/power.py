"""Bounded board co-simulation and rail load-step analysis. No arbitrary SPICE text."""
from pathlib import Path
import sys
import re
import functools
from copy import deepcopy
from collections import Counter,defaultdict

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"intent09"))
from cosim import (board_deck,refs,read,save,check,number,rail,pack,digest,solve,parse_pair,
                   serial,connectivity,version,VENDORS)
from simulator import run_deck

MODELS={"bss138":VENDORS["semi"][1],"1n4148":VENDORS["diode"][1],
 "1n5819":"493ee34f39d98e370f3177c030f11da55e9b86da644d53a79cc1bd2a49735f13",
 "mbr0520lt1":"e6f2dc66dfa56ffcebb06155e1019fc9d309ceb4f73f43c7f7eb8024a4cb9c3b",
 "2n3904":"5608c109b8d68d57798557991cee506661d031916f589325fad5ed10d82ccbf7",
 "mmbt3904lt1":"54d73dc1f1a992206f89873105f3ac4fc2e9a631353fbc138867f3087fc4c1e8"}


def models(folder):
    cards=[]
    for name,sha in MODELS.items():
        raw=(folder/name).read_bytes()
        check(digest(raw)==sha,"manufacturer model drift")
        txt=raw.decode("ascii").replace("\r","")
        if ".SUBCKT" in txt:
            end=txt.index("\n.ENDS")
            cards+=txt[txt.index(".SUBCKT"):end].splitlines()+[txt[end+1:].splitlines()[0]]
        else:
            cards+=txt[txt.index(".MODEL"):].strip().splitlines()
    return tuple(cards)


def electrical_data(doc):
    # Old EAGLE permits identically named libraries with different URNs.
    # Disambiguate on a transient analysis copy, never change stored XML names.
    doc=deepcopy(doc)
    for el in doc["sch"].findall(".//schematic/libraries/library"):
        if el.get("urn"):
            el.set("name",el.get("urn"))
    for part in doc["sch"].findall(".//parts/part"):
        if part.get("library_urn"):
            part.set("library",part.get("library_urn"))
    return doc


def features(doc):
    info=refs(doc)
    parts=doc["sch"].findall(".//parts/part")
    for part in parts:
        r=part.get("name")
        if r in info and not info[r]["value"] and part.get("device")=="-BSS138":
            info[r]["value"]="BSS138"
    return info


def coupled(info,cards):
    lines,obs,report=board_deck(info,cards)
    names=sorted({n for x in info.values() for n in x["nodes"]})
    ids={n:"0" if rail(n)==0 else "n"+str(i) for i,n in enumerate(names)}
    for i,(r,x) in enumerate(info.items()):
        if not x["value"].upper().startswith("AP2112"):
            continue
        pin=x["groups"][0]
        if pin.get("IN")!=pin.get("EN") or pin.get("GND")!="GND" or not pin.get("OUT"):
            continue
        src,dst=pin["IN"],pin["OUT"]
        v=report["rails"].get(dst)
        if not v or report["rails"].get(src,0)<v+.2:
            continue
        # Approximate enabled regulator, input loading from output current.
        a,b=ids[src],ids[dst]
        lines=[s for s in lines if s.split(" ")[0] not in ("V"+b,"R"+b)]
        lines.extend([f"Breg{i} ideal{i} 0 V=min({v},max(0,V({a})-.18))",
                      f"Vsense{i} ideal{i} sense{i} 0",f"Rout{i} sense{i} {b} .18",
                      f"Fload{i} {a} 0 Vsense{i} 1",f"Iq{i} {a} 0 50u"])
        report["used"][r]="enabled LDO proxy"
    for i,s in enumerate(list(lines)):
        if s.startswith("Cp") and re.fullmatch(r"Cp\d+g\d+",s.split()[0]):
            part,a,b,v=s.split()
            lines[i]=f"{part} c{i} {b} {v}"
            lines.extend([f"Resr{i} {a} t{i} .045",f"Lesl{i} t{i} c{i} 1.2n"])
    # Battery source only if its two pins are unambiguously identified.
    for i,(r,x) in enumerate(info.items()):
        if x["value"]=="CR1220" and len(x["nodes"])==2 and "GND" in x["nodes"]:
            n=next(n for n in x["nodes"] if n!="GND")
            if n=="VBAT":
                lines=[s for s in lines if s.split(" ")[0] not in {"V"+ids[n],"R"+ids[n],"I"+ids[n]}]
                report["rails"][n]=3
            if rail(n) is None or n=="VBAT":
                lines.extend([f"Vcell{i} cell{i} 0 3",f"Rcell{i} cell{i} {ids[n]} 25"])
                report["used"][r]="cell proxy"
    y=solve(tuple(lines),tuple(obs))
    report["deck"]=y["deck"]
    report["samples"]={n:[y[f"m{3*i+j}"] for j in range(3)] for i,n in enumerate(report["ports"])}
    offset=3*len(report["ports"])
    report["loads"]={n:[y[f"m{offset+2*i+j}"] for j in range(2)] for i,n in enumerate(report["rails"])}
    report["untested"]=sorted(set(info)-report["used"].keys())
    report["weak"]=[n for n,(hi,lo,up) in report["samples"].items()
        if n in report["drive"] and (lo>.8 or min(hi,up)<.7*report["rails"][report["drive"][n]])]
    return report


@functools.lru_cache(maxsize=1024)
def transient(values,ma=80,ns=800):
    check(1<=ma<=500 and 50<=ns<=5000 and len(values)<=80,"stimulus range")
    lines=["PDN impedance step","V1 src 0 3.3","Rs src t 1.2","Ls t rail 18n",
           f"Iload rail 0 pulse(0 {ma}m 1u 20n 20n {ns}n 12u)"]
    for i,c in enumerate(values):
        check(1e-14<=c<=.01,"bad capacitance")
        lines.extend([f"Re{i} rail a{i} .045",f"Le{i} a{i} b{i} 1.2n",f"C{i} b{i} 0 {c:.12g}"])
    lines.extend([".tran 3n 8u",".meas tran lo min v(rail) from=1u to=7u",
                  ".meas tran hi max v(rail) from=1u to=7u",".end"])
    x=run_deck(lines,["lo","hi"])
    return round(1000*max(3.3-x["lo"],x["hi"]-3.3),3)


def power_integrity(info):
    groups=defaultdict(dict)
    for r,x in info.items():
        if x["kind"]=="C" and len(x["nodes"])==2 and "GND" in x["nodes"]:
            for n in x["nodes"]:
                if rail(n):
                    groups[n][r]=number(x["value"])
    out={}
    for n,parts in groups.items():
        def step(values):
            return transient(tuple(sorted(values)))
        mv=step(parts.values())
        out[n]=dict(mV=mv,without={r:step(v for k,v in parts.items() if k!=r) for r in parts},
                    values=parts)
    return out
