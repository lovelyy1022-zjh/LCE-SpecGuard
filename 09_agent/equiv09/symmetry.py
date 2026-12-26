"""Post-trial symmetry audit. Keep the original scores and never reopen predictions for editing."""
import sys
from pathlib import Path
import re

from paired import (read,save,read_pair,source,group,parse_pair,check,manifest,digest,pack)
from bench import serial
from equivalence import equivalent


def fair(original,damaged,saved):
    """Apply the same electrical/display policy even if the original ID was recovered."""
    if equivalent(original,saved):
        return True
    before = parse_pair(damaged)
    after = parse_pair(saved)
    def names(doc,k):
        path = ".//parts/part" if k=="sch" else ".//elements/element"
        return {x.get("name") for x in doc[k].findall(path)}
    a = names(after,"sch") - names(before,"sch")
    b = names(after,"brd") - names(before,"brd")
    if len(a)!=1 or a!=b:
        return False
    r, = a
    if not re.fullmatch("[RC][0-9]+",r) or r not in names(parse_pair(original),"sch"):
        return False
    ids = names(after,"sch") | names(after,"brd")
    temp = next((r[0]+str(i) for i in range(90001,100000) if r[0]+str(i) not in ids),None)
    if temp is None:
        return False
    # Remap only the added part on this in-memory grading copy. Unrelated content is untouched.
    for root in after.values():
        for x in root.iter():
            field = {"part":"name","instance":"part","element":"name","pinref":"part",
                     "contactref":"element"}.get(x.tag)
            if field and x.get(field)==r:
                x.set(field,temp)
    return equivalent(original,serial(after))


def audit(root,summary,rows,load_case):
    changes = {}
    for arm,items in rows.items():
        changes[arm]=0
        for row in items:
            # No change to existing passes or to cases with no saved output.
            if not row["written"] or not row["sites"] or row["equivalent"]:
                continue
            saved,damaged=load_case(row["key"],arm)
            original=source(root,row["board"])
            check(not equivalent(original,saved),"score drift")
            if fair(original,damaged,saved):
                row["equivalent"]=True
                changes[arm]+=1
        s=summary[arm]
        s["all"]=group(items)
        for field in ("group","board","kind"):
            s[field]={str(v):group([x for x in items if x[field]==v]) for v in sorted({r[field] for r in items})}
        for field in ("unique","isolated"):
            s[field]=group([x for x in items if x[field]])
        s["genericUnique"]=group([x for x in items if x["unique"] and not x["library"]])
    summary["sameIdRegraded"]=changes
    return summary,rows


if __name__=="__main__":
    root=Path(sys.argv[1])
    summary,rows=(read(root/"combined.json"),read(root/"cases.json")) if (root/"combined.json").exists() else (
        read(root/"results.json"),read(root/"scored.json"))
    check(not any(summary[a]["all"]["failed"] for a in rows),"resolve run failures first")
    def load_case(key,arm):
        d=root/"predictions"/key
        if arm=="optIn":
            arm="preview" if (d/"preview").is_dir() else "old"
        return read_pair(d/arm),read_pair(root/"inputs"/key)
    check(digest(pack(manifest(root/"predictions")))==summary["predictions"]["sha"],"prediction drift")
    check(digest(pack(manifest(root/"inputs")))==summary["seal"]["inputs"],"input drift")
    check(digest(pack(manifest(root/"sources")))==summary["seal"]["sources"],"source drift")
    summary,rows=audit(root,summary,rows,load_case)
    save(root/"audited.json",summary)
    save(root/"audited_cases.json",rows)
