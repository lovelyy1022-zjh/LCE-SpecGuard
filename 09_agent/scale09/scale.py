"""Local, constrained semantic review. Only a projection of recognized circuits enters chat."""
import argparse
import json
import re
import urllib.request
from pathlib import Path
from catalog_scale import (AHC, BME, TP, TIMER, EXTRA, VOLTS, identify, limit, review,
                           read, require, encode, canonical)
from manual import legacy

MODELS = {"qwen3:1.7b":"8f68893c685c3ddff2aa3fffce2aa60a30bb2da65ca488b61fff134a4d1730e7",
          "qwen3:4b":"359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7"}
OPTIONS = dict(temperature=0, seed=42, num_ctx=2048, num_predict=100)
FIELDS = dict(address=["0x76","0x77","unknown"],out=["low","high","unknown"],
              ce=["enabled","disabled","unknown"])
SYSTEM = ("依据接线与手册推断三个独立稳态值。电源为高，GND为低，同名线等电位，逐级追踪反相器。"
          "忽略上拉、去耦等外围问题。address是地址，out是定时器输出，ce是充电使能。"
          "只输出JSON，证据不足填unknown。")
RULES = [EXTRA[x]["fact"] for x in (AHC,BME,TP)] + [
    "TLC555 RESET低强制输出低，优先级最高。否则同接TRIG与THRES的节点低于CONT的一半输出高，高于CONT输出低。"]


def api(endpoint, data=None):
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args):
            return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    req = urllib.request.Request("http://127.0.0.1:11439/api/"+endpoint,
        data=None if data is None else encode(data),headers={"Content-Type":"application/json"})
    with opener.open(req,timeout=180) as response:
        return json.load(response)


def check(model):
    tags = {x["name"]:x["digest"] for x in api("tags")["models"]}
    require(model in MODELS and tags.get(model)==MODELS[model], "unregistered model")
    return tags[model]


def wire(value):
    require(isinstance(value,str) and re.fullmatch("[A-Za-z0-9_]{1,24}",value), "unknown wire")
    return value


def projection(board, condition):
    groups, gates = {}, {}
    for part in board["components"]:
        name = identify(part)
        if name not in (AHC,BME,TIMER,TP):
            continue
        p = {pin["pinName"]:pin["net"] for pin in part["pins"]}
        ref = wire(part["designator"])
        if name==AHC:
            require(p["GND"]=="GND" and limit(AHC,"supply",VOLTS.get(p["VCC"]))=="pass","invalid supply")
            for j in range(1,7):
                output = p[str(j)+"Y"]
                if output:
                    require(output not in gates and output not in VOLTS,"ambiguous drive")
                    gates[wire(output)] = (wire(p[str(j)+"A"]),p["VCC"])
            continue
        require(name not in groups, "select one circuit per device type")
        if name==BME:
            require(all(pin["net"]=="GND" for pin in part["pins"] if pin["pinName"]=="GND")
                    and p["CSB"]==p["VDDIO"] and limit(BME,"io",VOLTS.get(p["VDDIO"]))=="pass"
                    and limit(BME,"vdd",VOLTS.get(p["VDD"]))=="pass","unverified I2C mode")
            groups[name] = dict(ref=ref,CSB=p["CSB"],VDDIO=p["VDDIO"],SDO=wire(p["SDO"]))
        elif name==TIMER:
            sample = condition[ref]
            ctrl,node = sample["control_mV"],sample["node_mV"]
            require(p["TRIG"] and p["THRES"]==p["TRIG"] and p["VDD"] in ("5V","3V3","VBUS")
                    and p["RESET"] in ("GND",p["VDD"]) and set(sample)=={"control_mV","node_mV"}
                    and all(type(x) is int and 0<x<VOLTS[p["VDD"]]*1000 for x in (ctrl,node))
                    and (2*node<ctrl or node>ctrl or p["RESET"]=="GND"), "undetermined timer")
            groups[name] = dict(ref=ref,RESET=p["RESET"],**sample)
        else:
            require(p["GND"]=="GND" and p["VCC"] in ("5V","VBUS"),"charger supply")
            groups[name] = dict(ref=ref,CE=wire(p["CE"]))
    require(set(groups)=={BME,TP,TIMER},"incomplete group")
    links = []
    for net,rail in [(groups[BME]["SDO"],groups[BME]["VDDIO"]),(groups[TP]["CE"],"5V")]:
        seen = set()
        while net in gates:
            require(net not in seen and len(seen)<6, "cycle or path too long")
            seen.add(net)
            src,vcc = gates[net]
            require(VOLTS[vcc]==VOLTS[rail], "unverified output level")
            links.append(dict(A=src,Y=net))
            net = src
        require(net=="GND" or VOLTS.get(net)==VOLTS[rail],"unverified strap")
    return dict(devices=groups,inverters=links)


def request(board,condition):
    # Validate net/pin consistency before projecting, including on the CLI path.
    run = review(encode(board))
    require(not run["failures"],"invalid board")
    data = dict(manual=RULES,connections=projection(board,condition))
    return dict(messages=[dict(role="system",content=SYSTEM),
                dict(role="user",content=json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(",",":")))],
                format=legacy.schema(**FIELDS),stream=False,think=False,options=OPTIONS,keep_alive="5m")


def decode(model, req, reply):
    if reply.get("model")!=model or not reply.get("done") or reply.get("done_reason")!="stop":
        return {}
    try:
        return legacy.decode(reply["message"]["content"],req["format"])
    except (KeyError,ValueError,TypeError):
        return {}


def electrical(board):
    run = review(encode(board))
    require(not run["failures"],"review failed")
    return {i["net"]:i["final"]["verdict"] for i in run["items"] if i["task"] in ("bus","power")}


def compare(pred, required):
    require(set(required)==set(FIELDS) and all(required[k] in v[:2] for k,v in FIELDS.items()),"bad requirements")
    return {k:"pending" if pred.get(k) not in v[:2] else
            "match" if pred[k]==required[k] else "review" for k,v in FIELDS.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("board",type=Path)
    parser.add_argument("condition",type=Path)
    parser.add_argument("--model",choices=list(MODELS),required=True)
    parser.add_argument("--targets",type=Path)
    args = parser.parse_args()
    board = read(args.board)
    req = request(board,read(args.condition))
    check(args.model)
    result = decode(args.model,req,api("chat",dict(model=args.model,**req)))
    print(json.dumps(dict(readOnly=True,rules=electrical(board),rawStates=result,
        advisory=compare(result,read(args.targets)) if args.targets else None),ensure_ascii=False,indent=2))
