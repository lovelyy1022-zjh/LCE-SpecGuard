"""Fresh follow-up for latent value faults after correcting an open contact."""
from pathlib import Path
import sys
import json
from concurrent.futures import ProcessPoolExecutor

from experiment import (HERE, source, read, save, pack, seal, digest, manifest, models, check,
                        parse_pair, read_pair, review, cases, fingerprint)
from screen import screen
from inspector import inspect
from bench import maps, serial
from intent import structural, apply
from power import electrical_data
from engine import encode
from symmetry import fair


def stamp(root):
    mark=seal(root)
    mark["code"].update({k:digest((HERE/k).read_bytes().replace(b"\r\n",b"\n"))
                         for k in ("screen.py","confirm.py","confirm_boards.json","confirm.md")})
    return mark


def freeze(root):
    (root/"inputs").mkdir()
    labels={}
    for i,board in enumerate(read(HERE/"confirm_boards.json")):
        src=source(root,i)
        check({k:digest(v) for k,v in src.items()}==board["files"],"source mismatch")
        for kind,pair,sites in cases(src,1900+i):
            if kind not in ("clean","atypical","commonR","commonC"):
                continue
            doc=parse_pair(pair)
            _,_,nets,want,actual,_=maps(doc)
            choices=[k for k in want if len(actual[k])==1 and actual[k][0][0]==want[k]
                     and k[0][:1] not in ("R","C")]
            pin=min(choices,key=lambda k:digest(pack([i,k,"single break"])))
            net,node=actual[pin][0]
            nets[net].remove(node)
            pair2=serial(doc)
            key=digest(pair2["sch"]+pair2["brd"])[:20]
            row=root/"inputs"/key
            row.mkdir()
            for ext,v in pair2.items():
                (row/("project."+ext)).write_bytes(v)
            labels[key]=dict(board=i,kind=kind,masked=bool(sites),
                             gold=fingerprint(src if sites else pair),checkpoint=fingerprint(pair))
    save(root/"labels.json",labels)
    save(root/"confirmation.json",stamp(root))
    print("frozen",len(labels))


def run_one(path):
    root=path.parent.parent
    folder=root/"predictions"/path.name
    folder.mkdir()
    data=read_pair(path)
    raw=parse_pair(data)
    d=electrical_data(raw)
    candidates={k:v for k,v in structural(d).items() if v and v[0]=="contact" and k.startswith("open:")}
    check(len(candidates)==1,"cannot isolate open")
    apply(d,candidates)
    pair=encode(d,raw)
    pair["sch"]=data["sch"]
    stage=folder/"stage"
    stage.mkdir()
    for ext,v in pair.items():
        (stage/("project."+ext)).write_bytes(v)
    disk=read_pair(stage)
    info=dict(initial=inspect(data,disk,()),extra=screen(data,disk))
    out=review(data,models(root/"models"),dest=folder/"copy")
    info["written"]=out["written"]
    if info["written"]:
        info["final"]=screen(data,read_pair(folder/"copy"))
    save(folder/"audit.json",info)


def flagged(a):
    return bool(a["blocks"] or a["concerns"])


def grade(root):
    pred=root/"predictions"
    check(read(root/"predict.json")["sha"]==digest(pack(manifest(pred))),"predictions changed")
    rows=[]
    for key,t in read(root/"labels.json").items():
        folder=pred/key
        doc=read(folder/"audit.json")
        check(fingerprint(read_pair(folder/"stage"))==t["checkpoint"],"unexpected structural edit")
        result=dict(key=key,kind=t["kind"],board=t["board"],masked=t["masked"],
                    initial=flagged(doc["initial"]),extra=flagged(doc["extra"]),written=doc["written"],
                    held=False,good=False)
        if result["written"]:
            saved=read_pair(folder/"copy")
            result.update(held=flagged(doc["final"]),
                          good=(fair(source(root,t["board"]),read_pair(root/"inputs"/key),saved)
                                if t["masked"] else fingerprint(saved)==t["gold"]))
        rows.append(result)
    def summarize(lst):
        return dict(n=len(lst),v1=sum(r["initial"] for r in lst),v2=sum(r["extra"] for r in lst),
                    written=sum(r["written"] for r in lst),passed=sum(r["good"] for r in lst),
                    heldGood=sum(r["held"] and r["good"] for r in lst),
                    heldBad=sum(r["held"] and not r["good"] for r in lst))
    result={k:summarize([r for r in rows if r["kind"]==k]) for k in sorted({r["kind"] for r in rows})}
    result.update(normal=summarize([r for r in rows if not r["masked"]]),
                  residual=summarize([r for r in rows if r["masked"]]),all=summarize(rows),
                  stamp=read(root/"confirmation.json"),predictions=read(root/"predict.json"))
    return result,rows


if __name__=="__main__":
    _,mode,work=sys.argv
    root=Path(work).resolve()
    if mode=="freeze":
        freeze(root)
    else:
        check(mode in ("run","verify") and stamp(root)==read(root/"confirmation.json"),"input drift")
        if mode=="run":
            dest=root/"predictions"
            dest.mkdir()
            with ProcessPoolExecutor(4) as pool:
                for i,_ in enumerate(pool.map(run_one,sorted((root/"inputs").iterdir()))):
                    if i%20==0:
                        print("predicted",i+1,flush=True)
            save(root/"predict.json",dict(sha=digest(pack(manifest(dest)))))
        report,rows=grade(root)
        check(stamp(root)==read(root/"confirmation.json"),"stamp drift")
        if mode=="run":
            save(root/"report.json",report)
            save(root/"detail.json",rows)
        else:
            check(read(root/"report.json")==report and read(root/"detail.json")==rows,"score drift")
        print(report["normal"],report["residual"])
