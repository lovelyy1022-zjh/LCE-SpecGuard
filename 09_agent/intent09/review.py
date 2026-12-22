"""Inspect a local EAGLE pair and optionally commit a validated copy to a new directory."""
import argparse
from pathlib import Path
from cosim import models,pack,read,check
from reconcile import analyze,repair


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("sch",type=Path)
    parser.add_argument("brd",type=Path)
    parser.add_argument("models",type=Path)
    parser.add_argument("--inventory",type=Path,help="JSON rows [kind, package, label, count]")
    parser.add_argument("--repair-copy",type=Path)
    args=parser.parse_args()
    raw={k:getattr(args,k).read_bytes() for k in ("sch","brd")}
    inventory=read(args.inventory) if args.inventory else None
    cards=models(args.models)
    if args.repair_copy:
        path=args.repair_copy.resolve()
        check(not path.exists() and path.parent.is_dir(),"new destination required")
        result=repair(raw,path,cards,inventory)
    else:
        result=analyze(raw,cards,inventory)
    print(pack(dict(result,releaseReady=False)).decode())


if __name__=="__main__":
    main()
