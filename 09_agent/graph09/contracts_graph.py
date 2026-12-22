"""Optional design contracts for the known I2C/charger/tied-timer projects."""
from pathlib import Path
import json
import sys
from logic_graph import BME, TP, TIMER, Circuit, audit, read
from copy_scale import assess, bus_review
from catalog_scale import MCU
from copy import deepcopy


def host_checks(board,graph):
    """A faulty sensor return or supply cannot erase the host's own requirements."""
    omit,scope = set(),set()
    for ref,(name,p) in graph.devices.items():
        if name==BME and (p["1"]!="GND" or p["7"]!="GND" or p["8"]!=p["6"] or p["2"]!=p["6"]):
            omit.add(ref)
        if name==MCU and all(p.get(n)=="GND" for n in ("23","35","47")):
            if all(p.get(n)=="3V3" for n in ("24","36","48")):
                scope.add("3V3")
                for n,role in [("42","SCL"),("43","SDA")]:
                    if (p.get(n) or "").upper().endswith(role):
                        scope.add(p[n])
    if not omit or not scope:
        return set()
    full = bus_review(board)
    sub = deepcopy(board)
    sub["components"] = [part for part in sub["components"] if part["designator"] not in omit]
    for net in sub["nets"]:
        net["pins"] = [at for at in net["pins"] if at.split(".")[0] not in omit]
    sub["nets"] = [net for net in sub["nets"] if net["pins"]]
    Circuit(sub,{})
    return {net+":"+state for net,state in bus_review(sub).items()
            if net in scope and full.get(net)=="pending" and
            state in ("missing_decoupling","missing_pullup","bad_resistor")}


def inspect(board, pcb=None):
    """Apply only to designs requiring the documented straps and timer topology."""
    graph = Circuit(board,{})
    issues,notes = assess(board,pcb)
    issues.update(host_checks(board,graph))
    for ref,(name,p) in graph.devices.items():
        def flag(num,reason):
            issues.add(f"{ref}.{num}:{reason}")
        if name==BME:
            for n in ("1","7"):
                if p[n]!="GND":
                    flag(n,"return")
            for n,signal in [("3","SDA"),("4","SCL")]:
                if not (p[n] or "").upper().endswith(signal):
                    flag(n,"bus_role")
        elif name==TIMER:
            if p["8"]=="GND":
                flag("8","supply_grounded")
            if not p["2"] or p["2"]!=p["6"]:
                flag("2","timing_pair")
            if p["5"]=="GND":
                flag("5","control_grounded")
        elif name==TP:
            if p["4"]=="GND":
                flag("4","supply_grounded")
            if p["3"]!="GND":
                flag("3","return")
    return issues,notes


if __name__=="__main__":
    board = read(Path(sys.argv[1]))
    issues,notes = inspect(board,read(Path(sys.argv[2])) if len(sys.argv)>2 else None)
    print(json.dumps(dict(readOnly=True,executed=False,ready=False,
        contract="I2C_76_enabled_charger_tied_timer",alerts=sorted(issues),notes=notes),indent=2))
