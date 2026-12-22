"""Inspect CAD files alone or with explicit, pinned release evidence."""
import argparse
from pathlib import Path
from versions import checked,bom
from power import models,check,parse_pair,electrical_data,read,pack
from guard_power import review


def evidence(project,revision,manifest,parts,old_sch=None,old_brd=None):
    items=bom(parts,manifest["bom"],project,revision)
    if old_sch is None and old_brd is None:
        return items,None
    previous=manifest["history"]
    prior=previous["revision"]
    check(prior!=revision and old_sch and old_brd,"expected prior pair")
    raw={k:checked(path,previous[k],project,prior) for k,path in (("sch",old_sch),("brd",old_brd))}
    return items,electrical_data(parse_pair(raw))


def main():
    p=argparse.ArgumentParser()
    for field in ("sch","brd","models"):
        p.add_argument(field,type=Path)
    for field in ("manifest","bom","old-sch","old-brd","repair-copy"):
        p.add_argument("--"+field,type=Path)
    p.add_argument("--project")
    p.add_argument("--revision")
    a=p.parse_args()
    known=None
    if any((a.manifest,a.bom,a.old_sch,a.old_brd,a.project,a.revision)):
        check(a.manifest and a.bom and a.project and a.revision,"incomplete release")
        known=evidence(a.project,a.revision,read(a.manifest),a.bom,a.old_sch,a.old_brd)
    raw=dict(sch=a.sch.read_bytes(),brd=a.brd.read_bytes())
    cards=models(a.models)
    report=review(raw,cards,known,a.repair_copy.resolve() if a.repair_copy else None)
    print(pack(report).decode())


if __name__=="__main__":
    main()
