"""Check an exported read-only schematic snapshot against component-owned PCB pads."""
from pathlib import Path
import argparse
from collections import Counter
from manual import read,require


def endpoints(parts,field,number):
    table={}
    for part in parts:
        for pin in part[field]:
            at=part["designator"]+"."+str(pin[number])
            require(at not in table,"duplicate endpoint")
            table[at]=pin.get("net") or ""
    return table


def compare_copy(snapshot,pcb):
    sch=endpoints(snapshot["components"],"pins","pinNumber")
    pc=endpoints(pcb["components"],"pads","padNumber")
    if not pc:
        return dict(state="no-layout",schematicPins=len(sch),pads=0)
    require(len(pc)==pcb["counts"]["pads"]==len(pcb["pads"]),"pad coverage")
    require(Counter(pc.values())==Counter(p.get("net") or "" for p in pcb["pads"]),"pad net mismatch")
    diffs=sorted(at for at in sch.keys()|pc.keys() if sch.get(at)!=pc.get(at))
    return dict(state="mismatch" if diffs else "matched",schematicPins=len(sch),pads=len(pc),
                matches=len(sch.items()&pc.items()),different=diffs)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("schematic",type=Path)
    parser.add_argument("layout",type=Path)
    args=parser.parse_args()
    print(compare_copy(read(args.schematic),read(args.layout)))
