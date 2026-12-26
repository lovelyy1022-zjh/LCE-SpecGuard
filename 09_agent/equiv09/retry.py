"""Recheck only failed predictions, one pair at a time. Never change sealed evidence."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from paired import (read,save,seal,digest,pack,check,manifest,score,predict_one,read_pair,
                    group,models)


def rejected(root):
    check(seal(root)==read(root/"seal.json"), "trial drift")
    check(digest(pack(manifest(root/"predictions")))==read(root/"outputs.json")["sha"],"output drift")
    for d in sorted((root/"predictions").iterdir()):
        failed = [read(d/(arm+".json")).get("failed",False) for arm in ("old","new")]
        if any(failed):
            check(all(failed), "asymmetric failure requires separate analysis")
            yield d.name


def replay(root, target):
    keys = list(rejected(root))
    check(keys and not target.exists(), "use a fresh retry summary for failed cases")
    labels = read(root/"labels.json")
    models(root/"models")
    rows = {a:[] for a in ("old","optIn","new")}
    nominal = {a:{} for a in rows}
    evidence = {}
    for i,key in enumerate(keys):
        # Source and model files are only read. A single pair and its outputs are transient.
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            for k in ("sources","models"):
                (work/k).symlink_to(root/k, target_is_directory=True)
            (work/"predictions").mkdir()
            inp = work/"inputs"/key
            inp.mkdir(parents=True)
            for k,v in read_pair(root/"inputs"/key).items():
                (inp/("project."+k)).write_bytes(v)
            predict_one(inp)
            sha = digest(pack(manifest(work/"predictions")))
            save(work/"outputs.json",dict(sha=sha))
            save(work/"labels.json",{key:labels[key]})
            save(work/"seal.json",read(root/"seal.json"))
            summary,detail = score(work)
            for arm in rows:
                row, = detail[arm]
                check(not row["failed"],"simulator still unavailable")
                rows[arm].append(row)
                nominal[arm].update(summary["coverage"].get(arm,{}))
            evidence[key] = sha
        if i%5==0:
            print("rescored",i+1,flush=True)
    check(keys==list(rejected(root)), "drift")
    result = dict(original=read(root/"outputs.json"),hashes=evidence,rows=rows,coverage=nominal)
    check(len(pack(result)) < 500000,"summary budget")
    save(target,result)


def combine(root, retry):
    check(retry["original"]==read(root/"outputs.json"), "wrong run")
    summary=read(root/"results.json")
    rows=read(root/"scored.json")
    summary["retry"]=dict(cases=len(retry["hashes"]), predictions=digest(pack(retry["hashes"])))
    for arm,items in rows.items():
        update={r["key"]:r for r in retry["rows"][arm]}
        check(set(update)==set(retry["hashes"])=={r["key"] for r in items if r["failed"]},"wrong retry set")
        for row in items:
            if row["key"] in update:
                other=update[row["key"]]
                check(all(other[f]==row[f] for f in ("kind","board","sites","unique","isolated","group")),
                      "label mismatch")
                row.update(other)
        # Old preview never re-solves clean boards. Reuse baseline coverage when absent.
        if arm == "optIn":
            summary["coverage"][arm] = {**summary["coverage"]["old"],**summary["coverage"].get(arm,{})}
        summary["coverage"][arm].update(retry["coverage"][arm])
        s=summary[arm]
        s["all"]=group(items)
        for field in ("group","board","kind"):
            s[field]={str(v):group([x for x in items if x[field]==v]) for v in sorted({r[field] for r in items})}
        for field in ("unique","isolated"):
            s[field]=group([x for x in items if x[field]])
        s["genericUnique"]=group([x for x in items if x["unique"] and not x["library"]])
    return summary,rows


if __name__=="__main__":
    _,mode,path,output = sys.argv
    root=Path(path).resolve()
    target=Path(output).resolve()
    if mode=="retry":
        replay(root,target)
    elif mode=="combine":
        summary,rows=combine(root,read(target))
        save(target.with_name("combined.json"),summary)
        save(target.with_name("cases.json"),rows)
        print(summary["new"]["all"])
    else:
        raise ValueError("retry or combine")
