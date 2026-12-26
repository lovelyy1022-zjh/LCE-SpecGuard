"""Post-seal paired scanner audit. Never feeds back into the repair trial."""
import argparse
from collections import Counter
from pathlib import Path
from scan_score import verify_report
from scan_calls import obj, check
from scan_inputs import read, save, sha
from scan_driver import final_snapshot, repair_lock, checklock
from remnant import scan


def tally(rows):
    lost = [r for r in rows if r["missing"]]
    def flags(r):
        return r["inspections"]["before"]
    def block(r):
        return any(f["block"] for f in flags(r))
    return dict(omissions=len(lost), other=len(rows)-len(lost),
                blocked=sum(map(block,lost)), otherBlocked=sum(block(r) and not r["missing"] for r in rows),
                located=sum(bool(set(r["truth"]) & set(r["scanSites"])) for r in lost),
                alarm=sum(bool(r["scanSites"]) for r in lost),
                otherAlarm=sum(bool(r["scanSites"]) and not r["missing"] for r in rows),
                matched=sum(any(f["slot"] for f in flags(r)) for r in lost))


def audit(root, report):
    verify_report(report)
    check(report["repair"] == repair_lock(root), "scanner changed")
    check(report["seal"] == sha((root/"sealed.json").read_bytes()), "unsealed result")
    check(final_snapshot(root) == obj(root/"sealed.json"), "saved state changed")
    for phase in (False,True):
        checklock(root, phase)
    main = [r for r in report["rows"] if r["group"]=="main"]
    residual = [r for r in report["rows"] if r["group"]=="residual"]
    stats = {}
    for name, data in (("main",main),("residual",residual)):
        stats[name] = tally(data)
    # Counterfactual check of the unchanged control outputs. Use each exact
    # decision file rather than the source or its original diagnosis.
    checks=[]
    for row in main:
        for key, mode in (("control","old"),("final","new")):
            if not row[key]["written"]:
                continue
            flags=scan(read(root/"decisions"/row["id"]/mode))
            if mode=="new":
                check(not any(f["block"] for f in flags),"released residual flag")
            checks.append(dict(id=row["id"],mode=mode,ok=row[key]["ok"],
                               blocked=any(f["block"] for f in flags),
                               precise=any("lost:"+f["ref"] in row["truth"] and f["alarm"] for f in flags)))
    for mode in ("old","new"):
        stats[mode]={}
        for ok in (True,False):
            group=[x for x in checks if x["mode"]==mode and x["ok"]==ok]
            stats[mode]["good" if ok else "bad"] = dict(total=len(group),
                blocked=sum(x["blocked"] for x in group), precise=sum(x["precise"] for x in group))
    stats["joint"]=dict(paths=sum(len(r["joint"]["paths"]) for r in main),
                        combinations=sum(len(r["joint"]["paths"])>2 for r in main),
                        vetoed=sum("residual vacancy" in r["pending"] for r in main))
    stats["cross"]=dict(reviewed=sum(len(r["cross"]) for r in main),
                        confirmed=sum(c["alarm"] for r in main for c in r["cross"].values()),
                        proposals=sum(c["replace"] for r in main for c in r["cross"].values()))
    check(final_snapshot(root)==obj(root/"sealed.json"),"mutated during scan")
    return dict(seal=report["seal"],stats=stats,items=checks)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("report",type=Path)
    p.add_argument("out",type=Path)
    args=p.parse_args()
    if args.out.exists():
        p.error("choose new output")
    result=audit(args.root,obj(args.report))
    save(args.out,result)
    print(result["stats"])
