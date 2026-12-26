"""After-scoring experiment. Project only two nets and anonymous IC pins for rating inference."""
from fractions import Fraction
from pathlib import Path
import argparse
import json
import re
from copy import deepcopy

from scan_inputs import read, save, sha, analyze, b
from scan_calls import obj, check, one
from joint_scan import gate, old, remnant, check_pair, marked
from grade_new import verdict
from field_facts import structural
from nominal_engine import estimates


def omitted_value(kind, label):
    """Conservative evidence flag for the auxiliary no-visible-nominal breakdown."""
    if not label:
        return False
    suffix = r"(?:(?:[KMR]|OHM)(?:\d+)?)" if kind=="R" else r"(?:[PNUMµΜ]?F)"
    return bool(re.match(r"^(?:\d+(?:\.\d+)?|\.\d+)"+suffix+r"(?=$|[^A-Z])",label.upper()))


def role_for(kind, nets, devices):
    """Require the relevant supply and function terminals on one device."""
    if len(set(nets)) != 2:
        return None
    found=set()
    for pins in devices:
        for name, net in pins:
            if net not in nets:
                continue
            other=next(n for n in nets if n!=net)
            mode={p.upper() for p,n in pins if n==other}
            pin=name.upper()
            if (kind=="R" and re.search(r"(?:^|[^A-Z])(?:NRES|NRST|NRESET|RESETN|RESET|RST)(?:$|[^A-Z])",pin)
                and mode & {"VCC","VDD","VDDIO","VCCIO","AVCC"}):
                found.add("pullup")
            if (kind=="C" and pin in {"VCORE","VCAP","VDDCORE","VREGOUT"}
                and mode & {"GND","VSS","AGND","DGND"}):
                found.add("decoupling")
    return next(iter(found)) if len(found)==1 else None


def rate(kind,nets,pins,guess,first):
    """No labels, device names, part numbers, libraries or peers are inputs."""
    role=role_for(kind,nets,pins)
    if not role or not guess or not first or not role==first["role"]==guess["role"]:
        return None
    if first["basis"]!="pin" or guess["basis"]!="device_function":
        return None
    q=Fraction(str(first["value"]))
    if q>0 and q==Fraction(str(guess["preferred"])) and guess["low"]<=q<=guess["high"]:
        return q


def project(root,key):
    """Re-read the exact masked requests and responses. Ignore unmasked model diagnoses."""
    result={}
    for stage in ("masked","options"):
        raw=(root/"working"/key/stage).read_bytes()
        answer=one(root/(stage+"-receipts")/(key+".json"),raw,False)["answer"]
        request=json.loads(json.loads(raw)["messages"][1]["content"])
        check(all(len(t)==3 for t in request["masked"]),"unexpected target fields")
        refs={t[0] for t in request["masked"]}
        check(not refs.intersection(t[0] for t in request["visible"]),"exposed target")
        if not answer:
            return {}
        if stage=="masked":
            prediction=estimates(answer,refs)
            result={r:(pkg,sorted(nets),prediction[r]) for r,pkg,nets in request["masked"] if r in prediction}
        else:
            choices={a["ref"]:a["first"] for a in answer["rows"]}
            return {r:(pkg,nets,result[r][2],choices[r]) for r,pkg,nets in request["masked"]
                    if r in choices and r in result and (pkg,sorted(nets))==result[r][:2]}


def mask_unused(doc):
    """Remove unused R/C device names, catalog identifiers, descriptions and attributes.
    A separate binder restores the chosen embedded definition only after prediction.
    """
    original={}
    users={(p.get("library"),p.get("deviceset")) for p in doc["sch"].findall(".//parts/part")}
    models=doc["sch"].findall(".//schematic/libraries/library")
    for lib in models:
        for i,ds in enumerate(lib.findall("devicesets/deviceset")):
            name=ds.get("name")
            if ds.get("prefix") not in {"C","R"} or (lib.get("name"),name) in users:
                continue
            alias=f"masked-{i}"
            check(not any(s.get("name")==alias for s in lib.findall("devicesets/deviceset")),"alias collision")
            ds.set("name",alias)
            for desc in ds.findall("description"):
                ds.remove(desc)
            for j,dev in enumerate(ds.findall("devices/device")):
                bind=(lib.get("name"),alias,str(j))
                check(bind not in original,"ambiguous hidden definition")
                original[bind]=(lib.get("name"),name,dev.get("name",""))
                dev.set("name",str(j))
                for child in list(dev):
                    if child.tag!="connects":
                        dev.remove(child)
    return original


def assemble(data,masked,path,cache):
    facts,parts,doc=analyze(data)
    hidden=deepcopy(doc)
    binder=mask_unused(hidden)
    options=remnant.slots(hidden)
    if len(options)!=1:
        return "no unique geometry"
    x=options[0]
    if x["model"] not in binder or any(p["kind"]==x["kind"] and p["pkg"]==x["pkg"] for p in parts.values()):
        return "placed reference or used definition"
    if any(e.get("package")==x["pkg"] and e.get("name","").startswith(x["kind"])
           for e in doc["brd"].findall(".//elements/element")):
        return "same package"
    pins=[tuple((p,n) for p,n in devices) for _,_,devices in facts["devices"]]
    match=[(g,a) for ref,(pkg,nets,g,a) in masked.items()
           if ref not in parts and ref.startswith(x["kind"]) and pkg==x["pkg"] and sorted(nets)==sorted(x["nets"])]
    if len(match)!=1:
        return "no matching pair of masked readings"
    q=rate(x["kind"],x["nets"],pins,*match[0])
    if not q:
        return "no pin and rating consensus"
    # Material binding cannot change the selected value. Keep original XML identities.
    bound=[o for o in remnant.slots(doc) if o["model"]==binder[x["model"]]
           and all(o[k]==x[k] for k in ("center","t","tr","rot","nets","ref","pkg"))]
    if len(bound)!=1:
        return "ambiguous binding"
    slot=dict(bound[0],value=marked(q,x["kind"]))
    direct={k:v for k,v in structural(parts).items() if v and k.startswith(("open:","value:"))}
    sketch=gate.assemble(doc,direct,slot)
    if not check_pair(data,sketch,direct,slot["ref"])["ok"] or remnant.scan(sketch):
        return "independent file veto"
    f,p,_=analyze(sketch)
    results=old.sweep(f,p,{slot["ref"]},cache)
    if any(not t["complete"] or t["violation"] for t in results):
        return "operating veto"
    saved=gate.snapshot(path,sketch)
    check(check_pair(data,saved,direct,slot["ref"])["ok"] and not remnant.scan(saved),"disk mismatch")
    return "preview"


def evaluate(root,report,out):
    check(sha((root/"sealed.json").read_bytes())==report["seal"],"decision mismatch")
    out.mkdir(parents=True,exist_ok=False)
    trials={}
    for r in report["rows"]:
        if r["group"]=="main" and r["masked"] and r["options"]:
            key=r["id"]
            data=read(root/"inbox"/key)
            trials[key]=assemble(data,project(root,key),out/key,out/"spice")
    save(out/"predictions.json",trials)
    manifest=obj(root/"truth"/"manifest.json")
    originals={}; items=[]
    for r in report["rows"]:
        if r["group"]!="main":
            continue
        key=r["id"]
        if not r["noPeer"] and not trials.get(key)=="preview":
            continue
        origin=manifest["cases"][key]["origin"]
        if origin not in originals:
            gold=b._seal_read(root/"truth"/"originals"/origin,manifest["originals"][origin])
            originals[origin]=gold,analyze(gold)[1],b._view(b._parse(gold))[0]
        gold,parts,view=originals[origin]
        lost=next((s[5:] for s in r["truth"] if s.startswith("lost:")),None)
        reason=trials.get(key,"no paired prompts")
        ok=reason=="preview" and verdict(out/key,gold,view,r["truth"],True)["ok"]
        items.append(dict(id=key,board=r["board"],strictPeer=r["strictPeer"],noPeer=r["noPeer"],
                          encoded=bool(lost and omitted_value(lost[0],parts[lost]["library"])),
                          reason=reason,ok=bool(ok),faults=len(r["truth"])))
    return dict(seal=report["seal"],phase="posthoc",screened=len(trials),items=items)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("ledger",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("summary",type=Path)
    a=p.parse_args()
    if a.summary.exists():
        p.error("choose a new summary path")
    stats=evaluate(a.root,obj(a.ledger),a.out)
    save(a.summary,stats)
    print("screened",stats["screened"],"additional hints",sum(x["encoded"] for x in stats["items"]))
    for x in stats["items"]:
        if x["strictPeer"] or x["reason"]=="preview":
            print(x)
