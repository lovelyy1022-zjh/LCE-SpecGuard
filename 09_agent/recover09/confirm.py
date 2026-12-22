"""Three disjoint projects for a one-shot post-policy confirmation. Never pool with replay."""
from pathlib import Path
import sys
from bench import (read,save,variants,HERE,check,stamp,pack,digest,fingerprint,models,manifest,total,read_pair)
from safe_review import review
from guard_power import review as previous


def signature(root):
    policy=["safe_review.py","confirm.py","confirm_boards.json"]
    return dict(**stamp(root),policy={f:digest((HERE/f).read_bytes().replace(b"\r\n",b"\n")) for f in policy})


def freeze(root):
    inputs=root/"inputs"
    inputs.mkdir()
    labels={}
    for i,b in enumerate(read(HERE/"confirm_boards.json")):
        raw={k:(root/"sources"/f"p{i}.{k}").read_bytes() for k in ("sch","brd")}
        check({k:digest(v) for k,v in raw.items()}==b["files"],"project drift")
        gold=fingerprint(raw)
        for kind,data,sites in variants(raw,i+6):
            key=digest(data["sch"]+data["brd"])[:16]
            d=inputs/key
            d.mkdir()
            for k,v in data.items():
                (d/("project."+k)).write_bytes(v)
            labels[key]=dict(board=i,kind=kind,sites=sorted(sites),gold=gold if sites else fingerprint(data))
    save(root/"labels.json",labels)
    save(root/"seal.json",signature(root))


def run(root,cards):
    out=root/"predictions"
    out.mkdir()
    for i,d in enumerate(sorted((root/"inputs").iterdir())):
        data=read_pair(d)
        for arm,fn in (("baseline",previous),("daily",review)):
            f=out/arm/d.name
            f.mkdir(parents=True)
            try:
                y=fn(data,cards,dest=f/"saved")
            except Exception as exc:
                print(type(exc).__name__,d.name,str(exc)[:120])
                y=dict(failed=True,written=False,findings={})
            save(f/"report.json",y)
        if i%20==0:
            print(i+1,flush=True)
    save(root/"prediction-seal.json",dict(sha=digest(pack(manifest(out)))))


def score(root):
    out=root/"predictions"
    seal=read(root/"prediction-seal.json")
    check(digest(pack(manifest(out)))==seal["sha"],"output drift")
    summary=dict(predictions=seal,seal=read(root/"seal.json"))
    detail={}
    for arm in ("baseline","daily"):
        rows=[]
        for key,x in read(root/"labels.json").items():
            folder=out/arm/key
            report=read(folder/"report.json")
            sites=x["sites"]
            found=sorted(report["findings"])
            written=report["written"]
            failed=report.get("failed",False)
            ok=bool(sites) and written and found==sites and not report["residual"] and (
                fingerprint(read_pair(folder/"saved"))==x["gold"])
            rows.append(dict(key=key,board=x["board"],kind=x["kind"],sites=sites,found=found,
                correct=not failed and bool(sites)==bool(found),written=written,fixed=ok,failed=failed))
        detail[arm]=rows
        summary[arm]=dict(all=total(rows),board={str(i):total([x for x in rows if x["board"]==i])
                                               for i in range(3)})
    return summary,detail


if __name__=="__main__":
    _,cmd,folder=sys.argv
    p=Path(folder)
    root=p/"confirm"
    if cmd=="freeze":
        freeze(root)
    else:
        check(cmd in ("run","verify") and signature(root)==read(root/"seal.json"),"input drift")
        if cmd=="run":
            run(root,models(p/"models"))
        s,d=score(root)
        check(signature(root)==read(root/"seal.json"),"input drift")
        if cmd=="run":
            save(root/"results.json",s)
            save(root/"scored.json",d)
        else:
            check(read(root/"results.json")==s and read(root/"scored.json")==d,"score drift")
        print(s["baseline"]["all"],s["daily"]["all"])
