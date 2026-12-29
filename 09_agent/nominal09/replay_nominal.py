"""Retrospective two-order evaluation. Do not schedule any network operations."""
from pathlib import Path
from collections import Counter
import argparse
from nominal_inputs import obj,check,read,save,sha
from nominal_run import checked,scan,gate,nominal,assess,chain
from exclusive_vote import collect
from compact_review import archive,previous
from publish_nominal import redact,issue
from recount_nominal import agreement


def rerun(old,dest):
    records=archive(old)
    votes=collect(records,dest/"old-paired",False)
    output=dest/"old-decisions"
    output.mkdir(exist_ok=True)
    results={}
    for token,job in sorted(records.items()):
        for k,ticket in job["keys"]:
            folder=old/"loops"/k
            case=obj(folder/"case.json")
            if case["mapping"].get("C")!=ticket:
                continue
            check(k not in results,"duplicate")
            branch=case["C"]
            state=read(folder/"current")
            check(chain.inspection(state)[0]==job["raw"],"candidate drift")
            data=checked(old,k)
            inv=scan.census(state,case["estimates"])
            check(inv==case["exit"],"scanner drift")
            first,second=[assess(data,state,branch,votes[token][side]["answer"],inv)
                         for side in ("first","second")]
            audit=nominal.inspect(state)
            guards=nominal.unchanged(nominal.inspect(data),audit,branch["plan"]["edits"])
            allow=first[0] and second[0]
            accepted=bool(allow and not guards["holds"] and not audit["alarms"] and not audit["watch"])
            if first[0]:
                if not (output/k).exists():
                    gate.snapshot(output/k,state)
                check(read(output/k)==state,"copy drift")
            results[k]=dict(A=first[0],B=allow,C=accepted,token=token,blocks=guards["holds"])
    lock=output/"decisions.json"
    if not lock.exists():
        save(lock,results)
    check(obj(lock)==results and len(results)==66,"old case ledger drift")
    previous.confirm(old)
    archive_report=obj(old/"release-report.json")
    check(archive_report["seal"]==sha((old/"locked.json").read_bytes()),"archive release drift")
    old_scores={r["id"]:r for r in archive_report["rows"] if r["C"]["reviewed"]}
    check(set(old_scores)==set(results),"old review inventory")
    for k,item in results.items():
        earlier=old_scores[k]
        item.update(group=earlier["group"],correct=earlier["C"]["correct"],board=earlier["board"])
        if item["A"]:
            check(read(output/k)==read(old/"loops"/k/"current"),"promoted diff")
    report=dict(decisions=results,seal=sha(lock.read_bytes()),votes={t:redact(v) for t,v in votes.items()})
    report["order"]=agreement(report["votes"])
    issue(Path(__file__).with_name("history.json"),report)
    print(report["order"])
    for a in "ABC":
        print(a,Counter((v["group"],v["correct"],v[a]) for v in results.values()))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("source",type=Path)
    p.add_argument("output",type=Path)
    a=p.parse_args()
    rerun(a.source,a.output)
