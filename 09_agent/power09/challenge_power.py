"""Separate sensitivity analysis. Alternate valid low-load specifications are hidden from the solver."""
from bench_power import source,maps,models,Path,sys,save,read,seal,check,parse_pair,serial,features,electrical_data
from engine import repair
from power import transient
from intent import library


def run(p):
    check(seal(p)==read(p/"seal.json"),"policy drift")
    cards=models(p/"models")
    dest=p/"counterfactuals"
    dest.mkdir()
    rows=[]
    for i in range(6):
        data=source(p,i)
        info=features(electrical_data(parse_pair(data)))
        for r,x in info.items():
            if x["kind"]!="C" or library(x):
                continue
            label,c=("47nF",47e-9) if "0603" in x["pkg"] else ("4.7uF",4.7e-6)
            # The alternate load is 10mA for 100ns. It permits 25mV excursion.
            mv=transient((c,),10,100)
            if mv>25:
                continue
            doc=parse_pair(data)
            for objects in maps(doc)[:2]:
                objects[r].set("value",label)
            case=dest/str(len(rows))
            case.mkdir()
            result=repair(serial(doc),case/"copy",cards)
            save(case/"report.json",result)
            rows.append(dict(board=i,ref=r,value=label,mV=mv,edited=result["written"],
                             flagged=bool(result["findings"])))
    save(dest/"rows.json",rows)
    result=dict(n=len(rows),edited=sum(r["edited"] for r in rows),flagged=sum(r["flagged"] for r in rows),
                stepmA=10,durationNs=100,budgetmV=25)
    save(dest/"summary.json",result)
    print(result)


if __name__=="__main__":
    run(Path(sys.argv[1]).resolve())
