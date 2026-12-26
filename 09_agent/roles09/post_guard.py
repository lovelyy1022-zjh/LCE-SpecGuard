"""Post-score diagnostic only. No changes to scores, files or release decisions."""
from pathlib import Path
import argparse
import re
from role_inputs import b, read, save, sha
from role_driver import obj, check, final_snapshot
from geo_rebuild import ends, templates, alternatives
from role_score import verify_report


def holes(names):
    """Exactly one unassigned number before the last integer, including position one."""
    gaps={}
    for k in ("R","C"):
        seq={int(r[1:]) for r in names if re.fullmatch(k+r"[1-9][0-9]{0,3}",r)}
        if len(seq)>=2 and max(seq)==len(seq)+1:
            gaps[k]=k+str(next(iter(set(range(1,max(seq)+1))-seq)))
    return gaps


def suspect(data):
    """Flag a numbering hole only with an unoccupied routed endpoint.
    Stronger match: both ends line up with an embedded land pattern on different nets.
    """
    doc=b._parse(data)
    parts,elems,_=b._objects(doc)
    gaps=holes(set(parts)|set(elems))
    if not gaps:
        return []
    sch,layers,packages=ends(doc)
    clues={net for net,seg in sch.values()}
    result={}
    for kind,_,_,_,links in templates(doc,packages):
        if kind not in gaps:
            continue
        ref=gaps[kind]
        for layer,pads in layers.items():
            level=0
            if any(n in clues and count==1 for n,count in pads.values()):
                level=1
            offsets=[(-x[3][0],x[3][1]) if layer=="16" else x[3] for x in links]
            for _,_,(n,a),(m,c) in alternatives(pads,offsets):
                if n!=m and min(a,c)==1:
                    level=max(level,2 if a+c>2 else 3)
            if level:
                result[ref]=max(level,result.get(ref,0))
    return [dict(ref=ref,level=v) for ref,v in sorted(result.items())]


def replay(root,out):
    rep=obj(root/"results.json")
    verify_report(rep)
    check(obj(root/"sealed.json")==final_snapshot(root),"decision drift")
    check(sha((root/"sealed.json").read_bytes())==rep["seal"],"trial digest")
    rows=[]
    for r in rep["rows"]:
        if r["group"]!="main" or not r["final"]["written"]:
            continue
        clues=suspect(read(root/"decisions"/r["id"]/"new"))
        rows.append(dict(id=r["id"],clues=clues,equivalent=r["final"]["ok"],
                         hits=sum("lost:"+x["ref"] in r["truth"] for x in clues)))
    stats=[]
    for level in (1,2,3):
        flagged=[r for r in rows if any(i["level"]>=level for i in r["clues"])]
        stats.append(dict(level=level,flagged=len(flagged),bad=sum(not r["equivalent"] for r in flagged),
                          good=sum(r["equivalent"] for r in flagged)))
    check(obj(root/"sealed.json")==final_snapshot(root),"decision drift")
    save(out,dict(postHoc=True,seal=rep["seal"],written=len(rows),stats=stats,rows=rows))
    print(stats)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    replay(args.root,args.output)
