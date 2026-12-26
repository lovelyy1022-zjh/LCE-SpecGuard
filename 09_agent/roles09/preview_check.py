"""Independent post-seal measurement of retained partial previews. No model access."""
import argparse
from pathlib import Path
from role_driver import obj, verify, checklock, final_snapshot, repair_lock, check
from role_inputs import b, read, sha, save
from reblind09.equivalence import assess
from role_score import verify_report


def retained_sites(truth, preview):
    selected=set()
    for site in preview:
        kind, tail=site.split(":")
        if site in truth:
            selected.add(site)
        elif kind=="lost" and tail[1:].isdigit() and 90000<int(tail[1:])<=99999:
            # Same reference policy as the electrical equivalence comparator.
            matches=[s for s in truth if s.startswith("lost:"+tail[0])]
            if len(matches)==1:
                selected.add(matches[0])
    return selected


def partial_reference(gold, damaged, remaining):
    # Start at the intact circuit and reproduce the exact unselected faults only.
    target=b._parse(gold)
    parts,elems,contacts=b._objects(target)
    badp,bade,_=b._objects(b._parse(damaged))
    for site in sorted(remaining):
        kind,where=site.split(":")
        ref,_,pad=where.partition(".")
        if kind=="lost":
            b._delete(target,ref)
        elif kind=="open":
            (_,net,pin),=[row for row in contacts[ref] if row[2].get("pad")==pad]
            net.remove(pin)
        else:
            check(kind in ("value","common"),"unexpected defect")
            elems[ref].set("value",bade[ref].get("value"))
            if kind=="common":
                parts[ref].set("value",badp[ref].get("value"))
    return b._serialize(target)


def audit(root,output):
    verify(root)
    rep=obj(root/"results.json")
    verify_report(rep)
    check(repair_lock(root)==rep["repair"],"repair drift")
    checklock(root,True)
    check(final_snapshot(root)==obj(root/"sealed.json"),"sealed output")
    path=root/"truth"/"manifest.json"
    check(sha(path.read_bytes())==obj(root/"freeze.json")["seal"],"labels")
    manifest=obj(path)
    items=[]
    for row in rep["rows"]:
        if row["group"]!="main" or not row["preview"]:
            continue
        key=row["id"]
        legacy=manifest["cases"][key]
        origin=legacy["origin"]
        gold=b._seal_read(root/"truth"/"originals"/origin,manifest["originals"][origin])
        damaged=b._seal_read(root/"inbox"/key,legacy["files"])
        base=root/"revised"/key
        dest=base/"rechecked" if (base/"rechecked").exists() else base/"branches"/"retained"
        pair=read(dest)
        expected=set(row["truth"])
        chosen=retained_sites(expected,row["preview"])
        ok=False
        if len(chosen)==len(row["preview"]):
            reference=partial_reference(gold,damaged,expected-chosen)
            ok=assess(reference,pair,sorted(chosen))["equivalent"]
        items.append(dict(id=key,retained=len(row["preview"]),remaining=len(expected-chosen),
                          equivalent=ok,rolledBack=any(c["rolledBack"] for c in row["checks"])))
    checklock(root,True)
    subset=[x for x in items if x["rolledBack"]]
    counts=dict(previews=len(items),equivalent=sum(x["equivalent"] for x in items),
                afterRollback=len(subset),afterRollbackEquivalent=sum(x["equivalent"] for x in subset))
    save(output,dict(seal=rep["seal"],postHoc=True,counts=counts,items=items))
    print(counts)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("output",type=Path)
    opts=parser.parse_args()
    audit(opts.root,opts.output)
