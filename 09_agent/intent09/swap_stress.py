"""Supplementary common-mode permutations invisible to the anonymous multiset."""
import sys
from pathlib import Path
from itertools import combinations
from cosim import HERE,models,refs,parse_pair,serial,connectivity,number,read,save,check,digest,pack
from intent import stock,repair,read_pair
from trial import source,manifest,seal,fingerprint,totals


def freeze_swaps(p,out):
    f=out/"inputs"
    f.mkdir(parents=True)
    labels={}
    for i,_ in enumerate(read(HERE/"boards.json")):
        raw=source(p/"sources",i)
        info=refs(parse_pair(raw))
        for a,b in combinations(sorted(r for r,x in info.items() if x["kind"]),2):
            x,y=info[a],info[b]
            if (x["pkg"],x["kind"])!=(y["pkg"],y["kind"]) or number(x["value"])==number(y["value"]):
                continue
            doc=parse_pair(raw)
            for objects in connectivity(doc)[:2]:
                objects[a].set("value",y["value"])
                objects[b].set("value",x["value"])
            data=serial(doc)
            check(stock(refs(doc))==stock(info),"not a permutation")
            key=digest(data["sch"]+data["brd"])[:14]
            d=f/key
            d.mkdir()
            for ext,v in data.items():
                (d/("project."+ext)).write_bytes(v)
            save(d/"stock.json",stock(info))
            labels[key]=dict(board=i,kind=x["kind"],sites=["common:"+a,"common:"+b],gold=fingerprint(raw))
    save(out/"labels.json",labels)
    save(out/"seal.json",dict(inputs=digest(pack(manifest(f))),labels=digest(pack(labels)),
        code=digest(Path(__file__).read_bytes().replace(b"\r\n",b"\n"))))


def run(p,out):
    stamp=read(out/"seal.json")
    cards=models(p/"models")
    f=out/"inputs"
    check(stamp["inputs"]==digest(pack(manifest(f))) and
          stamp["code"]==digest(Path(__file__).read_bytes().replace(b"\r\n",b"\n")),"stress drift")
    for d in sorted(f.iterdir()):
        for arm in ("blind","assisted"):
            target=out/"predictions"/arm/d.name
            target.mkdir(parents=True)
            evidence=read(d/"stock.json") if arm=="assisted" else None
            report=repair(read_pair(d),target/"output",cards,evidence)
            save(target/"report.json",report)
    labels=read(out/"labels.json")
    check(stamp["labels"]==digest(pack(labels)) and stamp["inputs"]==digest(pack(manifest(f))),"fixture drift")
    results=dict(seal=stamp)
    for arm in ("blind","assisted"):
        rows=[]
        for key,x in labels.items():
            target=out/"predictions"/arm/key
            report=read(target/"report.json")
            found=sorted(report["findings"])
            written=report["written"]
            sites=x["sites"]
            rows.append(dict(board=x["board"],sites=sites,kind=x["kind"],found=found,correct=bool(found),
                detected=bool(found),located=len(set(found)&set(sites)),written=written,failed=False,
                fixed=written and found==sites and fingerprint(read_pair(target/"output"))==x["gold"]))
        save(out/(arm+".json"),rows)
        results[arm]={k:totals([r for r in rows if k=="all" or r["kind"]==k]) for k in ("all","R","C")}
    save(out/"results.json",results)
    print(results)


if __name__=="__main__":
    p=Path(sys.argv[1]).resolve()
    check(seal(p)==read(HERE/"freeze.json"),"main trial changed")
    folder=p/"swaps"
    freeze_swaps(p,folder)
    run(p,folder)
