"""Predefined full-board perturbations. Probe limits and injection lists stay separate."""
import sys
from pathlib import Path
from copy import deepcopy
from eagle_root import discover,repair,inspect_board,amount,read_pair,patch,write_pair,need,pack,mapping
from eagle_copy import REGISTRY,original
from eagle_board import discover as previous,scan
from trial_board import manifest,canonical,save_file,load,sha
from root_engine import HERE

PAIRS=[[("R9","R10"),("R3","R5")],[("C2","R7"),("R5","R6")],
       [("R1","C1"),("R2","R3")],[("R1","C1"),("R4","R5")]]


def variants(raw,i):
    _,elements,pads=mapping(raw)
    refs=sorted({r for r,_ in pads if r[0] in "RC" and r[1:].isdigit()})
    def altered(r,f):
        v=amount(elements[r].get("value"))*f
        return f"{v*1e9:.8f}".rstrip("0").rstrip(".")+"nF" if r[0]=="C" else f"{v:.8f}".rstrip("0").rstrip(".")
    yield "clean",{}
    for r in refs:
        for f in (.27,3.7):
            yield "single",{r:altered(r,f)}
    for a,b in PAIRS[i]:
        # Include one equal ratio divider and one unchanged RC product.
        factors=(1.6,1.6) if i==0 and a=="R9" else (2.5,.4) if i==3 and a=="R1" else (.38,2.6)
        yield "double",{a:altered(a,factors[0]),b:altered(b,factors[1])}


def make(sources,p):
    p.mkdir()
    cases={}
    for i in range(len(REGISTRY)):
        raw=original(sources,i)
        parts=mapping(raw)[0]
        for kind,changes in variants(raw,i):
            data=raw
            for ref,new in changes.items():
                data=patch(data,ref,parts[ref].get("value"),new)
            key=f"v{len(cases):02d}"
            (p/key).mkdir()
            write_pair(p/key,data)
            cases[key]=dict(project=i,group=kind,changes=changes)
    return cases


def freeze(sources,p):
    dest=p/"real"
    dest.mkdir()
    keys=make(sources,dest/"input")
    need(len(keys)==76,"scope")
    save_file(dest/"truth.json",keys)
    lock=HERE/"real_freeze.json"
    save_file(lock,dict(code={n:sha(HERE/n) for n in ("eagle_root.py","real_root.py","root_engine.py")},
                        cases=len(keys),inputs=canonical(manifest(dest/"input")),labels=canonical(keys),
                        metric="All injected changes including unmodelled sites. Alarm on the affected probe counts "
                        "as branch detection; exact position credit only for changed locations. Strict restoration "
                        "requires both files byte-identical to originals. Sensitivity requires a solo alarm for "
                        "at least one perturbation. No exclusions after scoring."))
    print(sha(lock))


def totals(rows):
    return dict(n=len(rows),**{k:sum(r[k] for r in rows) for k in
        ("positive","correct","detected","positions","siteBranches","sites","extraSites","strict",
         "falseAlarm","edited","cleanEdited","oldCorrect","oldDetected")})


def run(sources,p,stamp):
    lock=HERE/"real_freeze.json"
    cfg=load(lock)
    need(sha(lock)==stamp and all(sha(HERE/k)==v for k,v in cfg["code"].items()),"code drift")
    root=p/"real"
    def intact():
        need(canonical(manifest(root/"input"))==cfg["inputs"],"source drift")
    intact()
    folder=root/"measured"
    folder.mkdir()
    for path in sorted((root/"input").iterdir()):
        raw=read_pair(path)
        result=repair(raw,folder/path.name)
        old=scan(previous(raw)[0])
        save_file(folder/path.name/"result.json",dict(new=result,old=old))
    intact()
    save_file(root/"seal.json",dict(freeze=stamp,files=manifest(folder)))
    summary,rows=score(sources,root,stamp)
    save_file(root/"results.json",rows)
    save_file(root/"summary.json",summary)
    print(pack(summary).decode())


def score(sources,root,stamp):
    cfg=load(HERE/"real_freeze.json")
    need(sha(HERE/"real_freeze.json")==stamp and canonical(manifest(root/"input"))==cfg["inputs"],"inputs")
    folder=root/"measured"
    keys=load(root/"truth.json")
    need(canonical(keys)==cfg["labels"] and load(root/"seal.json")==dict(freeze=stamp,files=manifest(folder)),"seal")
    rows=[]
    inventory=[]
    for k,y in keys.items():
        i=y["project"]
        raw=original(sources,i)
        pre=read_pair(root/"input"/k)
        final=read_pair(folder/k)
        reports=load(folder/k/"result.json")
        a=reports["new"]
        old=reports["old"]
        b,_,counts=discover(pre)
        need(a==inspect_board(b) and old==scan(previous(pre)[0]),"replay")
        changes=set(y["changes"])
        positive=bool(changes)
        alerted=bool(a["failed"])
        if not positive:
            inventory.append(dict(counts,uncovered=a["unassessed"]))
        implicated={r for n in a["failed"] for r in b["blocks"][n]["refs"]}
        selected=set(a["selected"])
        need(selected or pre==final,"unexpected edit")
        rows.append(dict(case=k,project=i,group=y["group"],truth=sorted(changes),selected=sorted(selected),
            positive=positive,correct=positive==alerted,detected=positive and alerted,positions=len(changes),
            siteBranches=len(changes&implicated),sites=len(changes&selected),extraSites=len(selected-changes),
            strict=positive and selected==changes and raw==final and changes<=implicated,
            action=a["action"],falseAlarm=not positive and alerted,edited=bool(selected),cleanEdited=not positive and bool(selected),
            oldCorrect=positive==bool(old["failed"]),oldDetected=positive and bool(old["failed"])))
    for i,z in enumerate(inventory):
        singles=[r for r in rows if r["project"]==i and r["group"]=="single"]
        z["sensitive"]=len({r["truth"][0] for r in singles if r["detected"]})
        z["both"]=sum(all(q["detected"] for q in singles if q["truth"]==[r]) for r in {x["truth"][0] for x in singles})
    return dict(freeze=stamp,seal=sha(root/"seal.json"),inventory=inventory,all=totals(rows),
        groups={g:totals([r for r in rows if r["group"]==g]) for g in ("clean","single","double")}),rows


if __name__=="__main__":
    if sys.argv[1]=="freeze":
        freeze(Path(sys.argv[2]),Path(sys.argv[3]))
    elif sys.argv[1]=="run":
        run(Path(sys.argv[2]),Path(sys.argv[3]),sys.argv[4])
