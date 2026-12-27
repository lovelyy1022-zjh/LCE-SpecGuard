"""Create a public ledger from verified scores, never copying XML, prompts, coordinates or session IDs."""
import argparse
import json
from pathlib import Path
from collections import Counter
from recount_single import check


def select(raw,names):
    return {k:raw[k] for k in names.split() if k in raw}


def public(report):
    summary=check(report)
    result=select(report,"model effort rates fees stages summary spice rules source revision baseline seal")
    result["rows"]=[]
    for r in report["rows"]:
        copy=select(r,"id board group kind truth templateFree noPeer through freeThrough nonRepeatThrough "
                      "commonFault local localOK inputDevices simulations probe guards barriers edits priorSteps preserved preview previewOK bill usage shared sameCandidate")
        copy["landing"]=select(r.get("landing") or {},"ref q reason candidateCount unique returnOutline drilled sharedJunction freeEnds claim")
        copy["devices"]=[select(d,"ref mode source supported violation") for d in r["devices"]]
        copy["steps"]=[select(d,"site cause accepted residual pending") for d in r["steps"]]
        for name in "ABC":
            copy[name]=select(r[name],"sites offered correct written ok preview previewOK strict commonPreview commonWritten")
        copy["cf"]=select(r["cf"],"passives usable measured scenarios skipped weak inferred balanced veto") if r["cf"] else None
        copy["joint"]=[select(x,"ref missing modes choice contradiction supported") for x in r["joint"]]
        copy["slots"]=[select(x,"kind ref basis freeEnds inferredLayout") for x in r["slots"]]
        copy["reconstruction"]=select(r.get("reconstruction") or {},
                    "ref guess q supported basis drilled inverse inferredLayout preview mode")
        for name in ("scan","finalScan"):
            body=r[name]
            copy[name]=dict(scanned=body["scanned"],devices=[select(a,"ref matched validMask assessed proof blocked result") for a in body["devices"]],alerts=[select(a,"site reason block") for a in body["alerts"]])
        copy["arbitration"]=[select(a,"site reason cleared") for a in r["arbitration"]]
        copy["individual"]=[select(a,"site reason ok") for a in r["individual"]]
        copy["proofs"]={ref:select(a,"q reason evidence unique conflict single block") for ref,a in r["proofs"].items()}
        result["rows"].append(copy)
    if check(result)!=summary:
        raise ValueError("redaction changed outcomes")
    return result


def publish(run,output):
    from single_inputs import obj,sha
    from single_flow import confirm
    confirm(run)
    source=obj(run/"single-report.json")
    if sha((run/"locked.json").read_bytes())!=source["seal"]:
        raise ValueError("seal")
    result=public(source)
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
