"""Offline evidence ablations, only on the projected visible input."""
from copy import deepcopy
import json
import argparse
from isolated import workspace,directory,native,load,need
from visible import decide


def translate(view,dx,dy):
    def move(p):
        p[0]+=dx
        p[1]+=dy
    for c in view["pins"]+view["occupied"]+view["padViaCenters"]:
        move(c)
    for t in view["tracks"]:
        move(t["a"])
        move(t["b"])
    for w in view["wires"]:
        a=w["line"]
        for i in range(0,len(a),2):
            a[i]+=dx
            a[i+1]+=dy


def remove_net_semantics(view):
    aliases={}
    def tag(s):
        if not s:
            return s
        return aliases.setdefault(s,"n"+str(len(aliases)))
    for p in view["pins"]:
        p[2]=tag(p[2])
    for row in view["wires"]+view["tracks"]:
        row["net"]=tag(row["net"])
    for t in view["templates"]:
        t["nets"]=[tag(x) for x in t["nets"]]


def scramble_numbering(view):
    names=sorted(set(view["symbols"])|set(view["footprints"]))
    mapping={s:s[:1]+str(i*3+100) for i,s in enumerate(names) if s.startswith(("R","C"))}
    for side in ("symbols","footprints"):
        view[side]=[mapping.get(s,s) for s in view[side]]
    for t in view["templates"]:
        t["ref"]=mapping[t["ref"]]


def ablate(clean):
    full=decide(clean)
    need(full["status"]=="proposed","no baseline proposal")
    def count(v):
        result=decide(v)
        return dict(status=result["status"],proposals=len(result["actions"]))
    shuffled=deepcopy(clean)
    for rows in shuffled.values():
        rows.reverse()
    need(decide(shuffled)==full,"ordering drift")
    shifted=deepcopy(clean)
    translate(shifted,430,-65)
    actions=decide(shifted)["actions"]
    need(len(actions)==len(full["actions"]),"translation changed scope")
    for a,b in zip(full["actions"],actions):
        for field in ("pcb","schematic"):
            x,y,r=a[field]
            need([round(x+430,4),round(y-65,4),r]==b[field],"coordinate leakage")
        need(all(a[k]==b[k] for k in ("ref","part","value","nets","peer")),"identity drift")
    opaque=deepcopy(clean)
    remove_net_semantics(opaque)
    renumbered=deepcopy(clean)
    scramble_numbering(renumbered)
    return dict(original=len(actions),permutationStable=True,translationStable=True,
                anonymizedNetworks=count(opaque),sparseReferences=count(renumbered),
                noTemplates=count(dict(clean,templates=[])))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("job")
    p.add_argument("trial")
    args=p.parse_args()
    with workspace():
        folder=native.isolate(directory(args.job)/directory(args.trial).name)
        print(json.dumps(ablate(load(folder/"view.json"))))
