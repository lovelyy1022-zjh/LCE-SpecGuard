"""Post hoc diagnosis only. Read sealed candidates and local decisions without changing the trial."""
from pathlib import Path
import argparse
import json
from collections import Counter
from batch_flow import confirm,obj,check,HERE
from compact_review import decode,project,sha
from batch_inputs import read,digest
from review_guard import checklist,quality
from publish_bench import issue


def diagnose(root):
    confirm(root)
    report=obj(root/"release-report.json")
    public=obj(HERE/"report.json")
    check(report["rows"]==public["rows"] and report["seal"]==public["seal"],"published cases differ")
    voters={}
    audit={}
    for r in report["rows"]:
        ticket=r["reviews"].get("C")
        if not ticket:
            continue
        folder=root/"loops"/r["id"]
        raw=(folder/ticket).read_bytes()
        vote=report["votes"][sha(raw)]
        query,index=project(raw)
        check(sha(query)==vote["tag"],"receipt drift")
        rec=obj(root/"local-review"/(vote["tag"]+".json"))
        response=decode(index,json.loads(rec["response"]["message"]["content"]))
        check(response==vote["answer"],"answer drift")
        voters[ticket]=quality(raw,response)
        if r["group"]!="main":
            continue
        current=read(folder/"candidate")
        branch=obj(folder/"case.json")["C"]
        result=checklist(current,branch,raw,response)
        audit[r["id"]]=dict(issues=result["reviewIssues"],unchecked=result["checkUntouched"])
    check(set(voters)==set(public["votes"]),"missing review")
    out=dict(seal=report["seal"],quality=voters,manual=audit,implementation=digest(HERE/"review_guard.py"))
    issue(HERE/"quality.json",out)
    print(Counter(v for problems in voters.values() for v in problems))
    print(Counter((r["C"]["written"],r["C"]["ok"],bool(audit[r["id"]]["unchecked"]))
                  for r in report["rows"] if r["id"] in audit))
    for r in report["rows"]:
        if r["id"] in audit and r["C"]["written"] and not r["C"]["ok"]:
            print(r["board"],[s[7:] in audit[r["id"]]["unchecked"] for s in r["truth"] if s.startswith("common:")])
    confirm(root)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    diagnose(parser.parse_args().root)
