"""Off-line paired order trials. Natural attributes and constructed controls stay separate."""
from collections import Counter
from copy import deepcopy
import argparse
import json
from pathlib import Path
import random
from xml.etree import ElementTree as ET

from release_inputs import b, sha, check, obj, analyze
from release_flow import confirm
from fresh_single import manufacturer_info
from role_score import restored
import view_order
import order_release
import one_proof as op


def control(original,r):
    """Add a synthetic order and selector, preserving both original markings, pads and nets."""
    ctx=op.base._parse(original["sch"],original["brd"])
    p=ctx[1].get(r)
    if not p or p["kind"]!="R" or not op.dl.joined(p):
        return
    size=op._case("R",p["pkg"])
    q=op.dl.value(p)
    if not size or not q or q!=int(q) or q<1 or q>1000000:
        return
    try:
        bound=op.base._identity(ctx[2],r,p,ctx[4])
        if not op._lands(ctx[4],ctx[2],bound[1],size):
            return
    except (ValueError,KeyError,TypeError,AttributeError,StopIteration):
        return
    if any(op.base._attribute(n,op._CODE) or op.base._attribute(n,op._MAKER) for n in bound):
        return
    if op._selected(bound[0],"R",size)-{q}:
        return
    for unit,scale in [("M",1000000),("K",1000),("R",1)]:
        if q>=scale:
            token=("%f"%(q/scale)).rstrip("0").rstrip(".")
            code=token.replace(".",unit) if "." in token else token+unit
            break
    if len(code)>4:
        return
    doc=b._parse(original)
    node=doc["sch"].find(".//parts/part[@name='"+r+"']")
    component=doc["brd"].find(".//elements/element[@name='"+r+"']")
    library=next(x for x in doc["sch"].findall(".//libraries/library") if x.get("name")==node.get("library"))
    family=next(x for x in library.findall("devicesets/deviceset") if x.get("name")==node.get("deviceset"))
    device=next(x for x in family.findall("devices/device") if x.get("name","")==node.get("device",""))
    choices=device.find("technologies")
    if choices is None:
        choices=ET.SubElement(device,"technologies")
        ET.SubElement(choices,"technology",name="")
    label=code
    existing=choices.findall("technology")
    if any(x.get("name")==label for x in existing):
        return
    active=next((x for x in existing if x.get("name","")==node.get("technology","")),None)
    if active is None:
        return
    new=deepcopy(active)
    new.set("name",label)
    choices.append(new)
    node.set("technology",label)
    ET.SubElement(component,"attribute",name="MF",value="Yageo")
    ET.SubElement(component,"attribute",name="MPN",value="RC"+size+"FR-07"+code+"L")
    return b._serialize(doc)


def trials(pair,r,seed,synthetic):
    yield "normal",pair
    for high in (False,True):
        doc=b._parse(pair)
        b._inject(doc,r,"common",random.Random(f"{seed}-{high}"),high=high)
        yield ("high" if high else "low"),b._serialize(doc)
    if synthetic:
        doc=b._parse(pair)
        element=doc["brd"].find(".//elements/element[@name='"+r+"']")
        tag=element.find("attribute[@name='MPN']")
        stale="22K" if op.dl.value(analyze(pair)[1][r])!=22000 else "33K"
        tag.set("value",tag.get("value").split("-07")[0]+"-07"+stale+"L")
        yield "stale",b._serialize(doc)


def infer(data):
    cards=view_order.inspect(data)
    proposals=sorted(r for r,c in cards.items() if c["discrepancy"])
    revisions={r:view_order.preview(data,[r]) for r in proposals}
    _,checks=order_release.establish(data,{"wide":{},"trials":[]},[])
    return cards,revisions,{r for r,c in checks.items() if c["clearance"] and c["discrepancy"]}


def evaluate_label(board,ref,original,synthetic,seed):
    original_q=op.dl.value(analyze(original)[1][ref])
    for label,data in trials(original,ref,seed,synthetic):
        cards,revisions,eligible=infer(data)
        row=cards.get(ref,{})
        target=label in {"low","high"}
        yield dict(board=board,ref=ref,label=label,synthetic=synthetic,
                   sha=sha(b._pack([sha(data[x]) for x in b._EXT])),
                   matched=bool(row and row["q"]==original_q),
                   proposed=ref in revisions,eligible=ref in eligible,
                   restored=bool(target and ref in revisions and restored(revisions[ref],b._parse(original),ref)),
                   additional=len(set(revisions)-{ref}))


def totals(rows):
    out={}
    for label in ("normal","stale","high","low","wrong"):
        group=[r for r in rows if r["label"]==label or
               label=="wrong" and r["label"] in {"high","low"}]
        out[label]=dict(cases=len(group),positions=len({(x["board"],x["ref"]) for x in group}),
                        projects=len({x["board"] for x in group}),distinct=len({x["sha"] for x in group}),
                        **{k:sum(x[k] for x in group) for k in
                           ("matched","proposed","eligible","restored","additional")})
    return out


def evaluate(root):
    confirm(root)
    path=root/"truth"/"manifest.json"
    check(sha(path.read_bytes())==obj(root/"freeze.json")["seal"],"changed original")
    manifest=obj(path)
    boards={x["origin"]:x["board"] for x in manifest["cases"].values()}
    rows=[]
    for o,files in sorted(manifest["originals"].items()):
        pair=b._seal_read(root/"truth"/"originals"/o,files)
        doc=b._parse(pair)
        refs=set(b._targets(doc))
        for r in sorted(refs & manufacturer_info(doc).keys()):
            rows.extend(evaluate_label(boards[o],r,pair,False,o+r))
        # At most two independent physical sites per board, before running any decoder.
        count=0
        for r in sorted(refs,key=lambda ref:sha((o+ref).encode())):
            trial=control(pair,r)
            if trial:
                rows.extend(evaluate_label(boards[o],r,trial,True,o+r))
                count+=1
                if count==2:
                    break
    return dict(rows=rows,natural=totals([r for r in rows if not r["synthetic"]]),
                constructed=totals([r for r in rows if r["synthetic"]]),
                seal=sha((root/"locked.json").read_bytes()))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("output",type=Path)
    args=cli.parse_args()
    evidence=evaluate(args.root)
    with args.output.open("x",encoding="utf8",newline="\n") as f:
        json.dump(evidence,f,sort_keys=True,indent=1)
        f.write("\n")
    for k in ("natural","constructed"):
        print(k,evidence[k]["wrong"],evidence[k]["stale"])
