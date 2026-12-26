"""Unlock clean pairs only after both decision sets are sealed. No outbound API."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import json
from scan_calls import obj, check, sol
from scan_inputs import save, sha


from role_score import grade_board as previous_grade, totals, verify_report as verify_basic


def grade_board(root,origin,files,cases):
    rows=previous_grade(root,origin,files,cases)
    for row in rows:
        plan=obj(root/"revised"/row["id"]/"staged.json")["new"]
        row.update(inspections=plan["inspections"],cross=plan["cross"],joint=plan["joint"])
        row["scanSites"]=sorted({"lost:"+v["ref"] for v in plan["inspections"]["before"]
                                 if v["alarm"] and v["ref"]})
    return rows


def verify_report(report):
    verify_basic(report)
    for r in report["rows"]:
        check(set(r["probe"])==set(r["old"])|set(r["rawProbe"]),"old residual")
        check(set(r["recheck"])==set(r["new"])|set(r["rawProbe"]),"new residual")
        if r["candidate"]["written"]:
            post=r["inspections"]["after"]
            check(post is not None and not any(v["block"] for v in post),"unresolved remnant")
        check(set(r["scanSites"])=={"lost:"+v["ref"] for v in r["inspections"]["before"]
                                     if v["alarm"] and v["ref"]},"alarm drift")


def grade(root):
    from scan_driver import verify, final_snapshot, checklock, repair_lock
    keys=verify(root)
    repair=repair_lock(root)
    check(obj(root/"sealed.json")==final_snapshot(root),"decision drift")
    for phase in (False,True):
        checklock(root,phase)
    data=(root/"truth"/"manifest.json").read_bytes()
    check(sha(data)==obj(root/"freeze.json")["seal"],"labels")
    manifest=json.loads(data)
    check(set(manifest["cases"])==set(keys),"inventory")
    rows=[]
    with ProcessPoolExecutor(max_workers=5) as pool:
        tasks=[pool.submit(grade_board,root,k,v,manifest["cases"]) for k,v in manifest["originals"].items()]
        for t in tasks:
            rows.extend(t.result())
    rows.sort(key=lambda r:r["id"])
    check(obj(root/"sealed.json")==final_snapshot(root),"changed during grading")
    report=dict(repair=repair,model=sol.MODEL,effort=sol.EFFORT,rates=sol.RATES,revision=obj(root/"revision.json"),
        seal=sha((root/"sealed.json").read_bytes()),rows=rows,summary=totals(rows))
    verify_report(report)
    from scorecard import summarize
    cross=summarize(rows)
    for k in ("main","triple","missing","unique","common","residual"):
        for stage in ("control","final"):
            for metric in ("writes","ok","bad","normalWrites"):
                check(cross[k][stage][metric]==report["summary"][k][stage][metric],"independent grading")
    save(root/"results.json",report)
    print(report["summary"]["costs"],flush=True)


if __name__=="__main__":
    import sys
    data=obj(Path(sys.argv[1]))
    verify_report(data)
    print("verified",data["summary"]["costs"]["total"])
