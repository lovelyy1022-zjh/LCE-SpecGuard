"""Export the sealed anonymous records and independently check their arithmetic."""
from pathlib import Path
from argparse import ArgumentParser
import json
from first import obj,sol,check
from grade_new import verify
from prepare_new import sha, core
from run_pair import stamp


def audit(d):
    verify(d)
    check(len(d["rows"])==160 and len({r["board"] for r in d["rows"]})==8,"wrong inventory")
    check(d["revision"]["code"]==stamp() and d["revision"]["first"]==d["plan"],"frozen version")
    check(d["rates"]==sol.RATES,"rates changed")
    extra=d["sensitivity"]
    check(len(extra["rows"])==14 and extra["cost"]==sol.cost([r["usage"] for r in extra["rows"]]),"control cost")
    seen=set()
    for r in extra["rows"]:
        check(r["stage"] in ("audit","probe") and (r["stage"],r["id"]) not in seen,"duplicate")
        row,=[x for x in d["rows"] if x["id"]==r["id"]]
        seen.add((r["stage"],r["id"]))
        check(r["prior"]["sites"]==row["second" if r["stage"]=="probe" else "after"],"bad link")
        if r["stage"]=="audit":
            check(row["veto"]==r["prior"]["stop"],"bad prior decision")
    cost=sol.cost([u for r in d["rows"] for u in r["usage"].values()]+[r["usage"] for r in extra["rows"]])
    check(cost==d["allCosts"] and cost["calls"]==413,"billing")
    return cost


def export(root):
    results=obj(root/"results.json")
    seal=obj(root/"freeze.json")
    check(results["plan"]==sha((root/"freeze.json").read_bytes()) and seal["code"]==core(),"initial trial")
    check(results["predictions"]==sha((root/"predictions.json").read_bytes()),"decision manifest")
    check(results["staged"]==sha((root/"staged_index.json").read_bytes()),"candidate manifest")
    extra=obj(root/"sensitivity.json")
    results["sensitivity"]=extra
    usage=[]
    for stage in ("first","audit","probe","masked"):
        for path in (root/(stage+"-receipts")).glob("*.json"):
            record=obj(path)
            check(record["hash"]==path.with_suffix(".started").read_text(encoding="ascii"),"request hash")
            usage.append(record["usage"])
    results["allCosts"]=sol.cost(usage)
    audit(results)
    return results


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("file",type=Path)
    p.add_argument("--export",type=Path)
    a=p.parse_args()
    if a.export:
        data=export(a.export)
        with a.file.open("x",encoding="utf8",newline="\n") as f:
            json.dump(data,f,ensure_ascii=False,indent=1,allow_nan=False)
            f.write("\n")
    d=obj(a.file)
    print(audit(d))
    for r in d["sensitivity"]["rows"]:
        if r["prior"]!=r["masked"]:
            print(r["stage"],r["prior"],r["masked"])
