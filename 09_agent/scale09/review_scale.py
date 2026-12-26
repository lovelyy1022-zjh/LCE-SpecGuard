"""Read-only delivery path. Report proof and optional suggestions separately."""
import argparse
import json
from pathlib import Path

from catalog_scale import (BME, TIMER, TP, MCU, AHC, HCT, AMP, VOLTS, EXTRA, DOCS,
                           documents, identify, limit, read, require)
from scale import MODELS, api, check, decode, projection, compare
from split_scale import questions
from answer_scale import state_for
from copy_scale import bus_review


def evidence(board):
    rows = []
    for part in board["components"]:
        name = identify(part)
        if not name:
            continue
        doc = EXTRA.get(name) or DOCS[name]
        ref = part["designator"]
        pins = {str(p["pinNumber"]):p["net"] for p in part["pins"]}
        row = dict(ref=ref,mpn=name,revision=doc["revision"],pages=doc["pages"],
                   origin="online" if name==MCU else "indexed",facts={})
        facts = row["facts"]
        if name==BME:
            facts["io"] = limit(BME,"io",VOLTS.get(pins["6"]))
            facts["vdd"] = limit(BME,"vdd",VOLTS.get(pins["8"]))
            if pins["1"]==pins["7"]=="GND" and facts["io"]==facts["vdd"]=="pass":
                if pins["2"]==pins["6"]:
                    facts["interface"] = "I2C"
                    facts["address"] = {"GND":"0x76",pins["6"]:"0x77"}.get(pins["5"],"pending")
                elif pins["2"]=="GND":
                    facts["interface"] = "SPI"
        elif name==MCU:
            facts["pins"] = {n:dict(net=pins[n],ft=ft,absoluteMaxV=None if ft else doc["nonFtAbsoluteMax"])
                             for n,ft in doc["ft"].items()}
        elif name==TP and pins["3"]=="GND" and pins["4"] in ("VBUS","5V"):
            facts["ce"] = {"GND":"disabled",pins["4"]:"enabled"}.get(pins["8"],"pending")
        elif name==TIMER and pins["4"]=="GND":
            facts["out"] = "low"
        elif name in (AHC,HCT,AMP):
            power,ground = ("5","2") if name==AMP else ("14","7")
            volts = VOLTS.get(pins.get(power)) if pins.get(ground)=="GND" else None
            facts["supply"] = limit(name,"supply",volts)
            if name in (AHC,HCT) and facts["supply"]=="pass":
                facts["tiedInputs"] = {p["pinNumber"]:limit(name,"inputLimit",VOLTS[p["net"]],volts)
                                       for p in part["pins"] if p["pinName"].endswith("A") and p["net"] in VOLTS}
        rows.append(row)
    return rows


def derive(board,condition):
    """Independent static evaluation on the explicitly constrained fragment."""
    data = projection(board,condition)
    devices = data["devices"]
    gates = {g["Y"]:g["A"] for g in data["inverters"]}
    # A second, unmodelled terminal on a derived strap may drive it too.
    allowed = set()
    for part in board["components"]:
        name = identify(part)
        for p in part["pins"]:
            if p["net"] in gates:
                role = p["pinName"]
                require((name==AHC and role[-1] in ("A","Y")) or (name,role) in ((BME,"SDO"),(TP,"CE")),
                        "unverified load or driver")
                allowed.add(p["net"])
    require(allowed==set(gates),"incomplete chain")

    def high(net):
        if net in gates:
            return not high(gates[net])
        return VOLTS[net]>0
    timer = devices[TIMER]
    active = timer["RESET"]!="GND" and 2*timer["node_mV"] < timer["control_mV"]
    return dict(address="0x77" if high(devices[BME]["SDO"]) else "0x76",
                out="high" if active else "low",ce="enabled" if high(devices[TP]["CE"]) else "disabled")


def analyze(board,condition=None,targets=None,model=None):
    result = dict(readOnly=True,ready=False,executed=False,rules=bus_review(board),evidence=evidence(board))
    if condition is None:
        require(targets is None and model is None,"conditions required")
        return result
    proof = derive(board,condition)
    result["derived"] = proof
    if targets is not None:
        result["checks"] = compare(proof,targets)
    if model:
        result["model"] = model
        result["advisory"] = {}
        try:
            check(model)
            for k,req in questions(board,condition).items():
                answer = decode(model,req,api("chat",dict(model=model,**req))).get("answer")
                value = state_for(k, answer) if answer else "unknown"
                result["advisory"][k] = dict(value=value,agrees=None if value=="unknown" else value==proof[k])
        except Exception as exc:
            result["modelError"] = type(exc).__name__
    return result


if __name__=="__main__":
    p = argparse.ArgumentParser()
    p.add_argument("board",type=Path)
    p.add_argument("--condition",type=Path)
    p.add_argument("--targets",type=Path)
    p.add_argument("--model",choices=list(MODELS))
    p.add_argument("--docs",type=Path)
    args = p.parse_args()
    if args.docs:
        documents(args.docs)
    result = analyze(read(args.board),read(args.condition) if args.condition else None,
                     read(args.targets) if args.targets else None,args.model)
    result["originalsChecked"] = 8 if args.docs else 0
    print(json.dumps(result,ensure_ascii=False,indent=2))
