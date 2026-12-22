"""Static, read-only signal tracing on identified devices in exported netlists."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scale09"))
from catalog_scale import (AHC, HCT, BME, TIMER, TP, EXTRA, DOCS, VOLTS, identify,
                           require, read, documents)
from catalog09 import HC, LVC
from copy_scale import bus_review
from review_scale import evidence

NOT = (AHC, HCT, HC, LVC)
SOURCES = {**EXTRA, **DOCS}
RAILS = {**VOLTS}
UNKNOWN = "unknown"


class Gap(ValueError):
    """An unsound cone stays local to the consumer that depends on it."""


def ensure(condition, message):
    if not condition:
        raise Gap(message)


class Circuit:
    def __init__(self, board, samples):
        self.samples = samples
        self.devices, self.sinks = {}, {}
        self.drivers = defaultdict(list)
        self.blockers = defaultdict(list)
        self.memo = {}
        self.active = set()
        expected = defaultdict(list)
        require(board["schemaVersion"]==1, "snapshot version")
        for part in board["components"]:
            ref = part["designator"]
            require(ref and ref not in self.devices and "." not in ref, "ambiguous device")
            name = identify(part)
            pins = {}
            for pin in part["pins"]:
                n,net = str(pin["pinNumber"]),pin["net"]
                require(n not in pins, "duplicate pin")
                pins[n] = net
                if net:
                    expected[net].append(ref+"."+n)
            self.devices[ref] = (name,pins)
            if name in (BME,TIMER,TP):
                self.sinks[ref] = {BME:"address",TIMER:"out",TP:"ce"}[name]
            for pin in part["pins"]:
                n,role,net = str(pin["pinNumber"]),pin["pinName"],pin["net"]
                if not net:
                    continue
                if name in NOT and role.endswith("Y"):
                    src, = [str(x["pinNumber"]) for x in part["pins"] if x["pinName"]==role[0]+"A"]
                    self.drivers[net].append((ref,n,src))
                elif name==TIMER and n=="3":
                    self.drivers[net].append((ref,n,None))
                elif net not in RAILS and not (
                        (name in NOT and role.endswith("A")) or (name==TIMER and n=="4")
                        or (name==TP and n=="8") or (name==BME and n in ("2","5"))):
                    self.blockers[net].append(ref+"."+n)
        declared = {n["net"]:sorted(n["pins"]) for n in board["nets"]}
        require(len(declared)==len(board["nets"]) and
                declared=={k:sorted(v) for k,v in expected.items()}, "inconsistent net index")

    def rail(self, net):
        ensure(net in RAILS and not self.drivers.get(net), "unknown or driven rail")
        return RAILS[net]

    def trace(self, net, voltage):
        ensure(net, "unconnected")
        if net in RAILS:
            volts = self.rail(net)
            ensure(volts in (0,voltage), "domain crossing")
            return bool(volts), (net,)
        key = (net,voltage)
        if key in self.memo:
            return self.memo[key]
        ensure(net not in self.active, "feedback")
        ensure(len(self.active)<64, "depth limit")
        ensure(not self.blockers.get(net), "unverified terminal")
        drivers = self.drivers.get(net,[])
        ensure(len(drivers)==1, "multiple drivers" if drivers else "floating")
        ref,out,src = drivers[0]
        name,pins = self.devices[ref]
        self.active.add(net)
        try:
            if name==TIMER:
                ensure(self.rail(pins["8"])==voltage, "timer domain crossing")
                value,path = self.timer(ref)
            else:
                low,high = SOURCES[name]["supply"]
                supply = self.rail(pins["14"])
                ensure(low<=supply<=high and pins["7"]=="GND" and self.rail(pins["7"])==0, "invalid gate supply")
                ensure(supply==voltage, "domain crossing")
                raw,path = self.trace(pins[src],supply)
                value = not raw
                path += (f"{ref}.{src} -> {ref}.{out} NOT ({name})",)
            self.memo[key] = value,path+(net,)
            return self.memo[key]
        finally:
            self.active.remove(net)

    def timer(self, ref):
        _,p = self.devices[ref]
        supply = self.rail(p["8"])
        ensure(self.rail(p["1"])==0 and supply in (3.3,5), "timer power")
        reset,path = self.trace(p["4"],supply)
        path += (ref+".4 RESET",)
        if not reset:
            return False,path+(ref+".3 reset low",)
        sample = self.samples.get(ref,{})
        u,v = sample.get("node_mV"),sample.get("control_mV")
        ensure(p["2"] and p["2"]==p["6"] and p["5"] and
               all(type(x) is int and 0<x<1000*supply for x in (u,v)), "unknown operating point")
        ensure(2*u<v or u>v, "state memory needed")
        return 2*u<v,path+(f"{ref}.3 node={u}mV control={v}mV",)

    def predict(self,ref):
        name,p = self.devices[ref]
        if name==TIMER:
            high,path = self.timer(ref)
            return ("high" if high else "low"),path
        if name==TP:
            supply = self.rail(p["4"])
            ensure(self.rail(p["3"])==0 and supply==5 and p.get("9","GND")=="GND","charger power")
            high,path = self.trace(p["8"],supply)
            return ("enabled" if high else "disabled"),path+(ref+".8 CE",)
        io = self.rail(p["6"])
        ensure(io==3.3 and self.rail(p["8"])==3.3 and self.rail(p["1"])==self.rail(p["7"])==0
               and p["2"]==p["6"], "unsupported sensor mode or supply")
        high,path = self.trace(p["5"],io)
        return ("0x77" if high else "0x76"),path+(ref+".5 SDO",)

    def solve(self):
        result = {}
        for ref,task in self.sinks.items():
            try:
                state,path = self.predict(ref)
                result[ref] = dict(task=task,state=state,path=list(path))
            except Gap as exc:
                result[ref] = dict(task=task,state=UNKNOWN,reason=str(exc))
        return result


def audit(board, samples, targets=None):
    rows = Circuit(board,samples).solve()
    for ref,target in (targets or {}).items():
        require(ref in rows, "unrecognized target")
        item = rows[ref]
        require(target in {"ce":["disabled","enabled"],"address":["0x76","0x77"],
                          "out":["low","high"]}[item["task"]],"invalid target")
        item["check"] = ("pending" if item["state"]==UNKNOWN else
                         "match" if target==item["state"] else "review")
    return dict(readOnly=True,ready=False,executed=False,states=rows,rules=bus_review(board),
                devices=evidence(board))


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("board",type=Path)
    parser.add_argument("--samples",type=Path)
    parser.add_argument("--targets",type=Path)
    parser.add_argument("--docs",type=Path)
    args = parser.parse_args()
    if args.docs:
        documents(args.docs)
    print(json.dumps(audit(read(args.board),read(args.samples) if args.samples else {},
                           read(args.targets) if args.targets else {}),ensure_ascii=False,indent=2))
