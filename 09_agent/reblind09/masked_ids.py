"""Supplementary sensitivity test for visible provisional IDs. Does not replace frozen answers."""
from pathlib import Path
from argparse import ArgumentParser
import json
import re
from copy import deepcopy

from first import obj,check,send,sha,one,sol
from field_request import dump
from chain import verdict,release,model_sites

PATTERN=re.compile(r"^[RC]9[0-9]{4}$")


def mask(raw):
    request=json.loads(raw)
    message=request["messages"][1]
    data=json.loads(message["content"])
    refs=[x[0] for k in ("passives","spans") for x in data[k]]
    replacements={}
    for ref in sorted(set(refs)):
        if PATTERN.fullmatch(ref):
            replacements[ref]=next(ref[0]+str(i) for i in range(1,90000) if ref[0]+str(i) not in refs
                                   and ref[0]+str(i) not in replacements.values())
    if not replacements:
        return None,None
    for k in ("passives","spans"):
        for row in data[k]:
            row[0]=replacements.get(row[0],row[0])
    message["content"]=dump(data)
    return json.dumps(request,ensure_ascii=False,separators=(",",":")).encode(),replacements


def run(root,cap):
    paths=sorted((root/"working").iterdir())
    cases={}
    context={}
    for path in paths:
        for stage in ("probe","audit"):
            if not (path/stage).is_file():
                continue
            raw=(path/stage).read_bytes()
            rewritten,table=mask(raw)
            if not table:
                continue
            key=sha((path.name+stage).encode())[:24]
            context[key]=(path,stage,table,raw)
            cases[key]=rewritten
    check(len(cases)==14,"unexpected subset")
    send(root,cases,"masked",cap)
    output=[]
    for key,(path,stage,table,raw) in context.items():
        screen=obj(path/"staged.json")["observations"][stage]["screen"]
        before=one(root/(stage+"-receipts")/(path.name+".json"),raw,False)
        receipt=one(root/"masked-receipts"/(key+".json"),cases[key],False)
        after=deepcopy(receipt["answer"])
        if after:
            inverse={v:k for k,v in table.items()}
            for alert in after["alerts"]:
                alert["ref"]=inverse.get(alert["ref"],alert["ref"])
        output.append(dict(id=path.name,stage=stage,prior=verdict(screen,before["answer"]),
                           masked=verdict(screen,after),usage=receipt["usage"]))
    doc=dict(rows=output,cost=sol.cost([r["usage"] for r in output]))
    with (root/"sensitivity.json").open("x",encoding="utf8") as f:
        f.write(dump(doc))
    print(doc["cost"],flush=True)
    for stage in ("probe","audit"):
        rows=[r for r in output if r["stage"]==stage]
        print(stage,len(rows),"changed stop",sum(r["prior"]["stop"]!=r["masked"]["stop"] for r in rows),
              "changed sites",sum(r["prior"]["sites"]!=r["masked"]["sites"] for r in rows))


if __name__=="__main__":
    p=ArgumentParser(allow_abbrev=False)
    p.add_argument("root",type=Path)
    p.add_argument("--send",type=int,default=0)
    a=p.parse_args()
    run(a.root,a.send)
