"""Historical EAGLE replay. All inputs are disclosed old designs."""
import argparse
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from catalogue import fitted
from part_trial import (sources, read, digest, key, mark, value, dump, patch,
                        save, load, require, lock)
from part_controls import changed


def replay(root, out):
    old = lock(root)
    answers = read(root / "truth.json")
    require(digest((root / "truth.json").read_bytes()) == old["truth"], "truth mismatch")
    require(sorted(answers["cases"]) == old["inputs"], "stale cohort")
    original = dict(sources(root))
    out.mkdir(parents=True)
    stats = {}
    events = []
    for stamp in old["inputs"]:
        pair = load(root / "blind" / stamp)
        require(key(pair)==stamp,"input hash")
        prior = fitted.prev.recover(pair)
        edits = fitted.recover(pair)
        after = None
        if edits:
            proposal = patch(pair,{ref:mark(ref,q) for ref,q in edits.items()})
            save(out / stamp,proposal)
            reopened = load(out / stamp)
            require(all(fitted.verify(reopened,r,q) for r,q in edits.items()),"reopen")
            require(not fitted.recover(reopened),"remaining conflict")
            require(patch(reopened,{r:value(pair,r)[0] for r in edits})==pair,"inverse mismatch")
            after = key(reopened)
        project = answers["owners"][stamp]
        ref, ratio = answers["cases"][stamp]
        refpair = original[project]
        expected = {ref:value(refpair,ref)[1]} if ref else {}
        correct = bool(edits and edits==expected and value(reopened,ref)[1]==expected[ref]
                       and patch(reopened,{ref:value(refpair,ref)[0]})==refpair)
        events.append(dict(input=stamp,project=project,ref=ref,ratio=ratio,output=after,
                           prior=bool(prior and prior==expected),writes=sorted(edits),
                           correct=correct))
    for project in original:
        rows = [r for r in events if r["project"]==project]
        stats[project] = dict(normal=sum(not r["ref"] for r in rows),
                              faults=sum(bool(r["ref"]) for r in rows),
                              prior=sum(r["prior"] for r in rows),
                              corrected=sum(r["correct"] for r in rows),
                              incorrect=sum(bool(r["writes"]) and not r["correct"] for r in rows),
                              controlWrites=sum(not r["ref"] and bool(r["writes"]) for r in rows))
    return dict(calls=0,history=True,models=fitted.DIGEST,stats=stats,records=events)


def vetoes(root):
    original = dict(sources(root))
    design = original["GaloisInc"]
    controls = {}
    faults = ["alternate","vendor","one-code","package","not-fitted","pads","conflicting",
              "stale-both"]
    for case in faults:
        tests = proposals = 0
        for ref in fitted.inspect(design):
            if case=="stale-both" and ref[0]!="R":
                continue
            corrupt=design if case=="stale-both" else patch(
                    design,{ref:"33k" if ref[0]=="R" else "33p"})
            tests+=1
            proposals+=bool(fitted.recover(changed(corrupt,ref,case)))
        controls[case]=dict(tests=tests,proposals=proposals)
    design = original["juchong"]
    for key in ("ALT_PART_NO_2","PART_NUMBER_2","P/N","MFR PART NO","PART#","MPN"):
        tests = proposals = 0
        for ref in fitted.inspect(design):
            pair=patch(design,{ref:"33k" if ref[0]=="R" else "33p"})
            require(ref in fitted.recover(pair),"positive fixture missing")
            doc=ET.fromstring(pair["brd"])
            board=doc.find(f".//elements/element[@name='{ref}']")
            ET.SubElement(board,"attribute",{"name":key,"value":"INCOMPATIBLE"})
            pair["brd"]=ET.tostring(doc,encoding="utf-8")
            proposals+=bool(fitted.recover(pair))
            tests+=1
        controls["conflict "+key]=dict(tests=tests,proposals=proposals)
    return controls


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("out",type=Path)
    options=parser.parse_args()
    doc=replay(options.root,options.out)
    doc["controls"]=vetoes(options.root)
    dump(options.out/"report.json",doc)
    print(doc["stats"],doc["controls"])
