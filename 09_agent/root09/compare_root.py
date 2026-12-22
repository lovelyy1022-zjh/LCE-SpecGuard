"""Post-trial paired replay on identical inputs, including previous release writes."""
from pathlib import Path
import sys
from real_root import HERE,load,save_file,need,sha,read_pair,original,score,repair,manifest
from eagle_board import repair_pair


def compare(sources,root,dest):
    stamp=sha(HERE/"real_freeze.json")
    summary,rows=score(sources,root,stamp)
    need(summary==load(HERE/"real.json") and rows==load(root/"results.json"),"score changed")
    dest.mkdir()
    before=manifest(root/"input")
    counts={"oldStrict":0,"newStrict":0,"oldOnly":0,"newOnly":0,"both":0,"neither":0,
            "oldCleanEdited":0,"extraOldSites":0,"oldBranchHits":0}
    for r in rows:
        k=r["case"]
        data=read_pair(root/"input"/k)
        old=dest/(k+"-old")
        new=dest/(k+"-new")
        old_report,_=repair_pair(data,old)
        new_report=repair(data,new)
        recorded=load(root/"measured"/k/"result.json")
        need(recorded==dict(new=new_report,old=old_report),"changed plans")
        need(read_pair(new)==read_pair(root/"measured"/k),"different repair")
        changed=set(old_report.get("selected",{}))
        affected=set(r["truth"])
        implicated={ref for group in old_report["localization"] for ref in group["refs"]}
        if not affected:
            counts["oldCleanEdited"]+=int(read_pair(old)!=data)
            continue
        target=original(sources,r["project"])
        success=changed==affected and affected<=implicated and read_pair(old)==target
        counts["extraOldSites"]+=len(changed-affected)
        counts["oldBranchHits"]+=len(affected&implicated)
        counts["oldStrict"]+=success
        counts["newStrict"]+=r["strict"]
        key=("both" if r["strict"] else "oldOnly") if success else ("newOnly" if r["strict"] else "neither")
        counts[key]+=1
        save_file(dest/(k+".json"),dict(oldStrict=success,newStrict=r["strict"]))
    need(before==manifest(root/"input"),"input drift")
    return counts


if __name__=="__main__":
    print(compare(*map(Path,sys.argv[1:4])))
