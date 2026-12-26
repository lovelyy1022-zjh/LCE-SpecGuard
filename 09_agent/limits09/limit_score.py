"""Unlock clean pairs only after both decision sets are sealed. No outbound API."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import json
from limit_calls import obj, check, sol
from limit_inputs import save, sha


from role_score import grade_board as previous_grade, totals
from grade_new import verdict
from limit_inputs import b
from collections import Counter
from decimal import Decimal


def summarize_rejection(rows):
    out={}
    for name,key,vote in (("control","previousCandidate","control"),
                         ("raw","candidate","rawAccepted"),("new","candidate","final")):
        eligible=[r for r in rows if r[key]["written"]]
        good=[r for r in eligible if r[key]["ok"] and r["truth"]]
        bad=[r for r in eligible if not r[key]["ok"]]
        def accepted(row):
            return row[vote] if vote=="rawAccepted" else row[vote]["written"]
        out[name]=dict(candidates=len(eligible),correct=len(good),invalid=len(bad),
                       wronglyRejected=sum(not accepted(r) for r in good),
                       wronglyReleased=sum(accepted(r) for r in bad))
    return out


def grade_board(root,origin,files,cases):
    from fresh_limits import classes
    rows=previous_grade(root,origin,files,cases)
    gold=b._seal_read(root/"truth"/"originals"/origin,files)
    doc=b._parse(gold)
    view=b._view(doc)[0]
    labels=classes(doc)
    for row in rows:
        key=row["id"]
        d=root/"revised"/key
        stage=obj(d/"staged.json")
        plan=stage["new"]
        decision=obj(root/"decisions"/(key+".json"))
        vote=decision["decisions"]["new"]
        row.update(inspections=plan["inspections"],cross=plan["cross"],joint=plan["joint"],
            batches=plan["batches"],wide=plan["wide"],iterations=plan["iterations"],
            dissent=vote["dissent"],rawAccepted=vote["raw"],initialStop=row["blocked"])
        row["blocked"]=bool(row["blocked"] and not vote["accepted"])
        row["previousCandidate"]=verdict(d/"control",gold,view,row["truth"],stage["old"]["candidate"])
        row.update(patched=decision["decisions"]["old"]["checks"].get("patched",False),
                   priorGate=decision["decisions"]["old"]["checks"],
                   independent=vote["checks"],parameters=plan["parameters"],
                   inputReview=plan["inputReview"])
        row["scanSites"]=sorted({"lost:"+x["ref"] for x in plan["inspections"]["before"]
                                 if x["alarm"] and x["ref"]})
        lost=next((x[5:] for x in row["truth"] if x.startswith("lost:")),None)
        for flag in ("noPeer","noClass","strictPeer","templateFree","hiddenValue"):
            row[flag]=bool(lost and labels[lost][flag])
    return rows


def summarize_extra(rows):
    main=[r for r in rows if r["group"]=="main"]
    out={"gate":summarize_rejection(main)}
    for label in ("templateFree","noPeer","strictPeer","missing","triple","common"):
        part=[r for r in main if (len(r["truth"])==3 if label=="triple" else r[label])]
        out[label]=summarize_rejection(part)
    return out


def verify_report(report):
    rows=report["rows"]
    check(all(not r["patched"] or r["priorCandidate"] for r in rows),"missing control")
    check(len({r["id"] for r in rows})==len(rows)==288,"case count")
    check(len({r["board"] for r in rows})==12,"board count")
    for board in {r["board"] for r in rows}:
        check(Counter(r["group"] for r in rows if r["board"]==board)=={"main":20,"residual":4},"split")
    check(totals(rows)==report["summary"],"base summary")
    check(summarize_extra(rows)==report["arbitration"],"gate summary")
    for row in rows:
        expected={"first","probe"}|{b["stage"] for b in row["batches"]}
        if row["priorCandidate"]:
            expected.add("audit")
        if row["candidate"]["written"] and not row["shared"]:
            expected.add("post")
        if row["masked"]:
            expected.add("masked")
        if row["options"]:
            expected.add("options")
        check(expected==set(row["usage"]),"stage coverage")
        check(sol.cost(list(row["usage"].values()))["usd"]==row["bill"],"receipt")
        check(row["templateFree"]==(row["strictPeer"] and row["noClass"]),"template class")
        check(not (row["noPeer"] and row["hiddenValue"]),"nominal signal")
        check(row["control"]["written"]<=row["previousCandidate"]["written"],"control provenance")
        if row["candidate"]["written"]:
            post=row["inspections"]["after"]
            check(post is not None and not any(v["block"] for v in post),"unresolved remnant")
        if row["final"]["written"]:
            check(row["independent"]["patched"] and not row["independent"]["veto"],"new safety gate")
            check(row["candidate"]==row["final"] and row["checks"] and row["attested"]
                  and not row["pending"] and not row["blocked"] and all(c["ok"] for c in row["checks"]),
                  "invalid promotion")
            check(row["rawAccepted"] or (row["dissent"] and all(x["cleared"] for x in row["dissent"])),
                  "unjustified override")
        targets=[t for group in row["batches"] for t in group["targets"]]
        check(len(set(targets))==len(targets) and set(row["wide"])<=set(targets),"mask coverage")
    check(sum(Decimal(r["bill"]) for r in rows)==Decimal(report["summary"]["costs"]["total"]["usd"]),
          "total fees")


def grade(root):
    from limit_driver import verify, final_snapshot, checklock, repair_lock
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
        seal=sha((root/"sealed.json").read_bytes()),rows=rows,summary=totals(rows),arbitration=summarize_extra(rows))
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
