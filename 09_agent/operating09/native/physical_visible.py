"""Optional post-decision physical comparison in two independent native copies."""
import argparse
import json

from isolated import workspace, directory, native, load, save, need, read_copy
from assess_visible import evaluate
from dual_audit import measure, verify, compare_fill


def physical(job, trial, *, offline=True):
    need(evaluate(job,trial)["accepted"],"requires a verified staged repair")
    write=load(trial/"write.json")
    mark=dict(file=write["file"])
    # Adapter for the existing native copper auditor. No BOM or original
    # schematic record needs to be exported to the actuator.
    receipt=trial/"receipt.json"
    if not offline and not receipt.exists():
        save(receipt,mark)
    need(load(receipt)==mark,"stored trial mismatch")
    before=read_copy(trial,write["file"])
    folder=native.isolate(trial/"physical") if offline else measure(job,trial,"physical")
    need(load(folder/"receipt.json")["archive"]==load(job/"fixture.json")["archive"],
         "archive receipt mismatch")
    need(before==read_copy(trial,write["file"]),"stage file changed")
    result=verify(folder)
    first,second=(load(folder/(key+".json")) for key in ("baseline","final"))
    result["otherPads"]=len(first["pads"])-len(first["pins"])
    result["fill"]=compare_fill(folder)
    result["physicalVerified"]=bool(
        len(first["pads"])==len(second["pads"]) and
        result["targetPads"]==2*len(load(trial/"decision.json")["actions"]) and
        all(result[k] for k in ("samePadProperties","otherPadsSame","registered","throughHole",
                                "stackEqual","samePourRules")) and
        all(row["outside100MilMm2"]==0 for row in result["fill"]) and
        result["drc"][0]==result["drc"][1])
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("job")
    p.add_argument("trial")
    p.add_argument("--capture",action="store_true",help="run the editor on two new copies")
    args=p.parse_args()
    with workspace():
        job=directory(args.job)
        trial=native.isolate(job/directory(args.trial).name)
        print(json.dumps(physical(job,trial,offline=not args.capture)))
