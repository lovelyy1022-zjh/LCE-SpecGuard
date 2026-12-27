"""Post-seal check of local copies. A correct edit cannot approve a partial board."""
from collections import Counter, defaultdict
from pathlib import Path
import argparse
import json
from single_inputs import b,check,obj,read,sha
from single_flow import confirm
from rated_guard import rated


def inventory(doc):
    marks=defaultdict(dict)
    contacts=defaultdict(list)
    for side,path in (("sch",".//parts/part"),("brd",".//elements/element")):
        for part in doc[side].findall(path):
            name=part.get("name")
            if name and name.startswith(("C","R")):
                check(side not in marks[name],"ambiguous marking")
                marks[name][side]=rated(part.get("value",""),name[0])
    for signal in doc["brd"].findall(".//signals/signal"):
        for contact in signal.findall("contactref"):
            key=(contact.get("element"),contact.get("pad"))
            contacts[key].append(signal.get("name"))
    return marks,contacts


def matches(original,current,action):
    tag,name=action.split(":",1)
    if tag=="open":
        key=tuple(name.split(".",1))
        return len(original[1].get(key,[]))==1 and original[1][key]==current[1].get(key)
    check(tag in ("common","value"),"unexpected local operation")
    before=original[0].get(name,{})
    after=current[0].get(name,{})
    return bool(before.get("sch") and before.get("brd") and before==after)


def grade(root):
    confirm(root)
    record=obj(root/"single-report.json")
    check(record["seal"]==sha((root/"locked.json").read_bytes()),"seal mismatch")
    path=root/"truth"/"manifest.json"
    check(sha(path.read_bytes())==obj(root/"freeze.json")["seal"],"manifest")
    m=obj(path)
    gold={}
    rows=[]
    counts=Counter()
    for case in record["rows"]:
        if case["group"]!="main" or not case["local"]:
            continue
        k=case["id"]
        case_label=m["cases"][k]
        origin=case_label["origin"]
        if origin not in gold:
            original=b._seal_read(root/"truth"/"originals"/origin,m["originals"][origin])
            gold[origin]=inventory(b._parse(original))
        current=inventory(b._parse(read(root/"loops"/k/"local")))
        correct=[s for s in case["local"] if s in case_label["sites"] and matches(gold[origin],current,s)]
        missed=sorted(set(case_label["sites"])-set(correct))
        extra=sorted(set(case["local"])-set(correct))
        counts.update(cases=1,actions=len(case["local"]),matched=len(correct),extra=len(extra),
                      whole=case["localOK"],unreleased=not case["C"]["written"],
                      withheldWhole=case["localOK"] and not case["C"]["written"],
                      missing=len(missed),triple=len(case["truth"])==3)
        rows.append(dict(id=k,matched=correct,extra=extra,missing=missed))
    return dict(seal=record["seal"],summary=dict(counts),rows=rows)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    result=grade(args.root)
    with args.output.open("x",encoding="utf8",newline="\n") as f:
        json.dump(result,f,allow_nan=False,sort_keys=True,indent=1)
        f.write("\n")
    print(result["summary"])
