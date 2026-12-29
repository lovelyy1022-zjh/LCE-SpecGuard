"""Create a public ledger from verified scores, never copying XML, prompts, coordinates or session IDs."""
import argparse
import json
from pathlib import Path
from collections import Counter
from recount_trial import check


def select(raw,names):
    return {k:raw[k] for k in names.split() if k in raw}


def public(report):
    counts=check(report)
    projected=select(report,"model effort rates fees stages summary spice rules source revision baseline seal")
    if "localReview" in report:
        projected["localReview"]=report["localReview"]
    projected["rows"]=[]
    for raw in report["rows"]:
        row=select(raw,"id board group kind truth templateFree noPeer through freeThrough nonRepeatThrough "
                   "commonFault probe shared usage bill edits local localOK localHits rebuilt advice remainingAdvice "
                   "inputDevices scanned decoded disputes compatible qualified unqualified previousLocal simulations residual blocked census inspected potential countercheck geometric channel")
        for k in "ABC":
            row[k]=select(raw[k],"sites offered correct written ok preview previewOK strict commonPreview "
                                 "commonWritten gap reviewed reasons")
        row["steps"]=[select(v,"site cause accepted residual pending") for v in raw["steps"]]
        row["notes"]=[select(v,"site reason cleared") for v in raw["notes"]]
        row["landing"]=select(raw["landing"] or {},"ref reason unique geometry nominal candidateCount inverse "
                                                  "returnOutline drilled claim freeEnds")
        projected["rows"].append(row)
    if check(projected)!=counts:
        raise ValueError("scoring changed during redaction")
    return projected


def publish(run,output):
    from trial_inputs import obj,sha
    from trial_flow import confirm
    confirm(run)
    source=obj(run/"release-report.json")
    if sha((run/"locked.json").read_bytes())!=source["seal"]:
        raise ValueError("seal")
    result=public(source)
    # Post-seal lineage check. Compare the actual two XML files, not just claimed sites.
    from trial_inputs import read
    for row in result["rows"]:
        k=row["id"]
        origin=run/"loops"/k
        written_path=run/"loop-verdicts"/k/"C"
        row["sameCandidate"]=bool(row["A"]["preview"] and row["C"]["preview"] and
                                  read(origin/"joint"/"selected")==read(origin/"current"))
        row["sameOldLocal"]=bool(row["previousLocal"] and row["C"]["written"]
                                and read(origin/"joint"/"local")==read(written_path))
        row["sameNewLocal"]=bool(row["local"] and row["C"]["written"]
                                and read(origin/("channel" if row["channel"] else "joint/local"))==read(written_path))
        if row["C"]["written"] and row["rebuilt"] and not row["sameNewLocal"]:
            raise ValueError("released file differs from reconstructed local candidate")
    missing=Counter()
    for f in (run.parent/"interruptions").glob("*/interruption.json"):
        record=obj(f)
        stage=record["stage"]
        key=record["key"]
        if not (run/(stage+"-receipts")/(key+".json")).is_file():
            raise ValueError("missing receipt for resumed job")
        if (run/(stage+"-receipts")/(key+".started")).read_text("ascii")!=record["hash"]:
            raise ValueError("resumed request changed")
        missing[stage]+=1
    result["interrupted"]=dict(missing)
    with output.open("x",encoding="utf8",newline="\n") as f:
        for k,v in sorted(result.items()):
            if f.tell():
                f.write(",\n")
            else:
                f.write("{\n")
            f.write(json.dumps(k)+":")
            if k=="rows":
                f.write("[\n"+",\n".join(json.dumps(x,sort_keys=True,allow_nan=False) for x in v)+"\n]")
            else:
                f.write(json.dumps(v,sort_keys=True,allow_nan=False))
        f.write("\n}\n")
    if obj(output)!=result:
        raise ValueError("publication drift")
    print("verified",result["seal"],result["fees"],dict(missing))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("run",type=Path)
    p.add_argument("output",type=Path)
    args=p.parse_args()
    publish(args.run,args.output)
