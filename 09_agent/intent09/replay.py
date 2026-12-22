"""Post-development replay. Keep separate from the first sealed scores."""
import sys
from pathlib import Path
from cosim import HERE,models,read,save,check,digest,pack,refs,parse_pair
from intent import stock,read_pair
from reconcile import repair
from trial import seal,fingerprint,totals,manifest


def replay(p):
    check(seal(p)==read(HERE/"freeze.json"),"main drift")
    swap=read(p/"swaps/seal.json")
    check(swap["inputs"]==digest(pack(manifest(p/"swaps/inputs"))),"stress drift")
    check(swap["labels"]==digest((p/"swaps/labels.json").read_bytes()),"label drift")
    cards=models(p/"models")
    root=p/"replay"
    root.mkdir()
    sets={"main":(p/"frozen/pairs",p/"frozen/truth.json"),"swap":(p/"swaps/inputs",p/"swaps/labels.json")}
    for cohort,(inputs,_) in sets.items():
        for d in sorted(inputs.iterdir()):
            out=root/cohort/d.name
            out.mkdir(parents=True)
            result=repair(read_pair(d),out/"output",cards,read(d/"stock.json"))
            save(out/"report.json",result)
    summary=dict(policy=digest((HERE/"reconcile.py").read_bytes().replace(b"\r\n",b"\n")),
                 predictions=digest(pack(manifest(root))))
    for cohort,(inputs,labels) in sets.items():
        rows=[]
        for key,x in read(labels).items():
            out=root/cohort/key
            report=read(out/"report.json")
            sites=x["sites"]
            found=sorted(report["findings"])
            written=report["written"]
            fixed=False
            if written:
                saved=read_pair(out/"output")
                check(stock(refs(parse_pair(saved)))==read(inputs/key/"stock.json"),"stock deviation")
                fixed=found==sites and fingerprint(saved)==x.get("gold",x.get("original"))
            rows.append(dict(key=key,sites=sites,found=found,correct=bool(sites)==bool(found),
                detected=bool(found),located=len(set(found)&set(sites)),written=written,failed=False,
                fixed=fixed,reconciled=bool(report.get("reconciled"))))
        save(root/(cohort+".json"),rows)
        summary[cohort]=dict(**totals(rows),reconciled=sum(r["reconciled"] for r in rows))
    save(root/"results.json",summary)
    print(summary)


if __name__=="__main__":
    replay(Path(sys.argv[1]).resolve())
