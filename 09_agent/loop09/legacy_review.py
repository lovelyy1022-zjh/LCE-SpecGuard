"""Out-of-period developer replay, using the final releases of each earlier study."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import argparse
from loop_inputs import BASE,obj,read,save,check
from review_risk import review


def replay(item):
    root,key,good=item
    tags=review(read(root/"inbox"/key),read(root/"decisions"/key/"new"))
    return good,tags


def older(history):
    stats={}
    for name in ("limits09","arbiter09","rescan09"):
        root=history/name/"run1"
        report=obj(BASE.parent/name/"report.json")
        records=[(root,r["id"],r["final"]["ok"]) for r in report["rows"]
                 if r["group"]=="main" and r["final"]["written"]]
        check(all((root/"decisions"/key/"new"/"board.brd").exists() for root,key,_ in records),
              "missing historical results")
        with ProcessPoolExecutor(max_workers=3) as pool:
            signals=list(pool.map(replay,records))
        results={}
        for key,omit in (("functional",{"mixed parallel bank","inferred capacitor"}),
                         ("capacitance",{"mixed parallel bank"}),("all",set())):
            veto=[ok for ok,tags in signals if set(tags)-omit]
            results[key]=dict(intercepted=len(veto)-sum(veto),lost=sum(veto))
        stats[name]=dict(checked=len(records),wrong=sum(not item[2] for item in records),
                         originalSeal=report["seal"],stats=results)
    return dict(stage="historical replay only, no new injection or inference",archive=stats)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder",type=Path)
    cli.add_argument("output",type=Path)
    args=cli.parse_args()
    result=older(args.folder)
    print(result)
    save(args.output,result)
