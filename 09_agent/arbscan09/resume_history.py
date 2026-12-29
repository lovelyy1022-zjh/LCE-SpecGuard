"""Restart the untouched archived GPT requests after the documented credit rejection, never local variants."""
import argparse
from pathlib import Path
from compact_review import archive,sha,check,obj,save,previous
from limit_calls import one,sol


def reconcile(records,folder):
    paid={}
    for path in folder.glob("*.started"):
        check(path.stem in records and path.read_text("ascii")==sha(records[path.stem]["raw"]),
              "unexpected attempt")
        check(path.with_suffix(".json").exists(),"unresolved attempt; reconcile provider before any retry")
        paid[path.stem]=one(path.with_suffix(".json"),records[path.stem]["raw"],False)
    check(set(paid)=={p.stem for p in folder.glob("*.json")},"orphan receipt")
    return paid


def resume(old,run,cap=0):
    records=archive(old)
    probe=run/"replay"/"review-receipts"
    token=min(records)
    # This directory is reserved for the single known rejected request. Keep the marker intact.
    check({x.name for x in probe.iterdir()}=={token+".started"} and
          (probe/(token+".started")).read_text("ascii")==sha(records[token]["raw"]),
          "unexpected probe inventory")
    check(token=="0863fa903c512d80bc0c4971","not the known 429")
    folder=run/"restored"/"review-receipts"
    paid=reconcile(records,folder)
    missing=sorted(set(records)-set(paid))
    check(cap in (0,1,len(missing)) and 0<=cap<=36,"use 1 for probe or exact remaining count")
    if cap:
        check(bool(paid) or cap==1,"one paid probe first")
        for key in missing[:cap]:
            item=one(folder/(key+".json"),records[key]["raw"],True)
            paid[key]=item
            print("confirmed",len(paid),sol.cost([x["usage"] for x in paid.values()]),flush=True)
    check(paid==reconcile(records,folder),"receipt drift")
    print("verified",len(paid),"of",len(records))
    return paid


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument("previous",type=Path)
    p.add_argument("work",type=Path)
    p.add_argument("--cap",type=int,default=0)
    a=p.parse_args()
    resume(a.previous,a.work,a.cap)
