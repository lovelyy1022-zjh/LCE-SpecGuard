"""Sealed local paired experiment. Never dispatch a paid request from these phases."""
import argparse
from pathlib import Path
from nominal_inputs import check_inputs,check,obj,save,sha,digest,HERE
from run_pair import snapshots
import exclusive_vote as review


def stamp(root,create=False):
    names=["nominal_run.py","nominal_score.py","exclusive_vote.py","nominal_check.py",
           "../arbscan09/recount_bench.py","../oneside09/recount_single.py","policy.md",
           "catalogue/__init__.py","catalogue/fitted.py","catalogue/models.json",
           "../arbscan09/evidence/part_evidence.py","../independent09/supply/panasonic.json"]
    locked=dict(files={f:digest(HERE/f) for f in names},freeze=sha((root/"freeze.json").read_bytes()))
    path=root/"rules.json"
    if create and not path.exists():
        save(path,locked)
    check(obj(path)==locked,"changed repair rule")
    return locked


def prepared(root):
    return snapshots(root,["inbox","first-requests","loops","loop-physics"])


def catalog(root):
    check(obj(root/"prepared.json")==prepared(root),"proposals changed")
    records={}
    for k in sorted(check_inputs(root)["jobs"]):
        folder=root/"loops"/k
        for name,h in obj(folder/"case.json")["requests"].items():
            raw=(folder/name).read_bytes()
            check(0<len(raw)<50000 and sha(raw)==h,"changed review")
            record=records.setdefault(h,dict(raw=raw,keys=[]))
            check(record["raw"]==raw,"ambiguous review")
            record["keys"].append((k,name))
    return records


def observations(root,send=False):
    records=catalog(root)
    votes=review.collect(records,root/"local-review",send)
    group={k:{} for k in check_inputs(root)["jobs"]}
    for token,e in records.items():
        for k,name in e["keys"]:
            group[k][name]=votes[token]
    print("reviews",len(votes),sum(len(x) for x in group.values()),flush=True)
    return group,votes


def seal(root):
    return dict(code=stamp(root),cases=snapshots(root,["local-review","loop-verdicts"]),
                base=sha((root/"prepared.json").read_bytes()))


def confirm(root):
    check(obj(root/"prepared.json")==prepared(root),"proposal drift")
    check(obj(root/"locked.json")==seal(root),"decision seal drift")


def main(root,phase):
    jobs=check_inputs(root)["jobs"]
    stamp(root,phase=="lock")
    if phase=="grade":
        confirm(root)
        from nominal_score import grade
        grade(root)
        confirm(root)
    elif phase=="prepare":
        import nominal_run
        empty={k:{t:dict(answer=None) for t in row["requests"]} for k,row in jobs.items()}
        nominal_run.prepare(root,empty)
        save(root/"prepared.json",prepared(root))
    elif phase=="review":
        observations(root,True)
    elif phase=="finish":
        import nominal_run
        nominal_run.finish(root,observations(root)[0])
        check(obj(root/"prepared.json")==prepared(root),"changed proposals")
        save(root/"locked.json",seal(root))
        confirm(root)
        print("sealed",sha((root/"locked.json").read_bytes()))
    stamp(root)
    check_inputs(root)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument("phase",choices="lock prepare review finish grade".split())
    p.add_argument("root",type=Path)
    args=p.parse_args()
    main(args.root,args.phase)
