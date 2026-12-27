"""Post-seal diagnostic only. Match reconstructed sites without relaxing the official score."""
from collections import Counter
from pathlib import Path
import argparse
import json
from single_inputs import b,check,obj,read,sha
from reblind09 import equivalence as eq


def part(gold,edited,ref):
    before=b._objects(gold)
    after=b._objects(edited)
    survivors=set(after[0])&set(after[1])
    added=survivors-set(before[0])
    if ref in survivors:
        added.add(ref)
    result=dict(inserted=bool(added),readable=False,network=False,geometry=False,nominal=False,both=False)
    if len(added)!=1:
        return result
    try:
        source=eq._site(gold,before,ref)
        target=eq._site(edited,after,next(iter(added)))
        result.update(readable=True,network=source["ends"].keys()==target["ends"].keys(),
                      nominal=source["value"]==target["value"] and source["ref"][0]==target["ref"][0],
                      geometry=eq._compatible(source,dict(target,value=source["value"])),
                      both=eq._compatible(source,target))
    except (ValueError,KeyError,TypeError,ArithmeticError,LookupError,AttributeError,StopIteration):
        result["readable"]=False
    return result


def diagnostic(root):
    from single_flow import confirm
    confirm(root)
    report=obj(root/"single-report.json")
    check(report["seal"]==sha((root/"locked.json").read_bytes()),"seal drift")
    files=root/"truth"/"manifest.json"
    check(sha(files.read_bytes())==obj(root/"freeze.json")["seal"],"label drift")
    labels=obj(files)
    docs={}
    records=[]
    for row in report["rows"]:
        if row["group"]!="main" or not row["kind"].startswith("lost"):
            continue
        ref,=[s[5:] for s in row["truth"] if s.startswith("lost:")]
        key=row["id"]
        origin=labels["cases"][key]["origin"]
        if origin not in docs:
            docs[origin]=b._parse(b._seal_read(root/"truth"/"originals"/origin,labels["originals"][origin]))
        info={"id":key,"groups":["all",row["kind"]]}
        if len(row["truth"])==3:
            info["groups"].append("triple")
        for name in ("through","templateFree","noPeer","freeThrough","nonRepeatThrough"):
            if row[name]:
                info["groups"].append(name)
        for arm,path in [("A","examined"),("B","examined"),("C","selected")]:
            summary=dict(preview=row[arm]["preview"],caseOK=row[arm]["previewOK"])
            if summary["preview"]:
                data=read(root/"loops"/key/path)
                summary.update(part(docs[origin],b._parse(data),ref))
                check(not summary["caseOK"] or summary["both"],"inconsistent site")
            info[arm]=summary
        info["C"].update(released=row["C"]["written"],complete=row["C"]["ok"],
                       siteOK=bool(row["C"]["written"] and info["C"].get("both")))
        info["drillEvidence"]=bool(row["slots"])
        records.append(info)
    check(len(records)==120,"missing case count")
    names=sorted({s for row in records for s in row["groups"]})
    output={}
    for name in names:
        group=[r for r in records if name in r["groups"]]
        result=dict(n=len(group),drillEvidence=sum(r["drillEvidence"] for r in group))
        for k in "ABC":
            count=Counter()
            for r in group:
                count.update(r[k])
            result[k]=dict(count)
        output[name]=result
    return dict(stage="after sealed grading",seal=report["seal"],groups=output,rows=records)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    info=diagnostic(args.root)
    with args.output.open("x",encoding="utf8",newline="\n") as f:
        json.dump(info,f,sort_keys=True,indent=1)
        f.write("\n")
    print(info["groups"])
