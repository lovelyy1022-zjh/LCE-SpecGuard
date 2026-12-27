"""Supplementary paired nominal challenge, separately identified from the primary blind cohort.

Freeze the challenge algorithm before reading the original boards. The solver is
given only one possibly damaged pair at a time. It cannot read the scoring key.
"""
from collections import Counter
from copy import deepcopy
from fractions import Fraction
import argparse
import json
from pathlib import Path
import random

from single_inputs import analyze,b,sha,read,check,obj,save,digest
from single_flow import confirm
from fresh_single import manufacturer_info
from joint_scan import gate,marked
import one_proof
import device_limits as dl
from selective import verified
from role_score import restored

SEED=28091301


def visit(data):
    """No target name, manufacturer list from other files, answers or history."""
    rows=one_proof.infer_all(data,{},())
    parts=analyze(data)[1]
    out={}
    for r,t in rows.items():
        out[r]=dict(reason=t["reason"],single=t["single"],unique=t["unique"],
                    conflict=t["conflict"],block=t["block"],q=t["q"])
        if t["conflict"] and t["unique"] and all(
                (a:=dl.rated(parts[r][side],r[0])) and a[1] is None for side in ("sch","pcb")):
            site="common:"+r
            value=marked(Fraction(str(t["q"])),r[0])
            trial=gate.assemble(analyze(data)[2],{site:value},None)
            audit=one_proof.infer(trial,r)
            if (audit and audit["unique"] and not audit["conflict"] and audit["q"]==t["q"]
                    and verified(data,trial,[site])):
                out[r]["candidate"]=trial
    return out


def gather(root):
    confirm(root)
    before=obj(root/"freeze.json")
    truth=root/"truth"
    check(sha((truth/"manifest.json").read_bytes())==before["seal"],"truth seal")
    manifest=obj(truth/"manifest.json")
    boards={v["origin"]:v["board"] for v in manifest["cases"].values()}
    checks=[]
    for origin,files in sorted(manifest["originals"].items()):
        gold=b._seal_read(truth/"originals"/origin,files)
        doc=b._parse(gold)
        targets=sorted(set(b._targets(doc)) & manufacturer_info(doc).keys())
        for r in targets:
            for high in (True,False):
                modified=deepcopy(doc)
                seed=f"{SEED}_{origin}_{r}_{int(high)}"
                b._inject(modified,r,"common",random.Random(seed),high=high)
                data=b._serialize(modified)
                checks.append((boards[origin],r,high,data,gold))
    return checks


def evaluate(root):
    tasks=gather(root)
    rows=[]
    for board,r,high,data,original in tasks:
        predictions=visit(data)
        truth=b._parse(original)
        t=predictions.get(r,{})
        candidate=t.get("candidate")
        originalValue=dl.value(analyze(original)[1][r])
        passed=bool(candidate and restored(candidate,truth,r))
        rows.append(dict(board=board,ref=r,upper=high,single=t.get("single",False),
                 exact=t.get("unique",False),flag=t.get("conflict",False),
                 reason=t.get("reason","unavailable"),matches=bool(t.get("unique") and originalValue==t["q"]),
                 corrected=passed,attempted=bool(candidate),
                 otherAlerts=sum(v["conflict"] for k,v in predictions.items() if k!=r),
                 sha=sha(b._pack([sha(data[k]) for k in b._EXT]))))
    totals=dict(projects=len({r["board"] for r in rows}),
                positions=len({(r["board"],r["ref"]) for r in rows}),
                distinctInputs=len({r["sha"] for r in rows}),cases=len(rows))
    for field in ("single","exact","flag","matches","attempted","corrected","otherAlerts"):
        totals[field]=sum(r[field] for r in rows)
    totals["reasons"]=dict(Counter(r["reason"] for r in rows))
    return dict(stage="supplement after primary decision seal",seed=SEED,
                source=sha((root/"locked.json").read_bytes()),code=digest(Path(__file__)),
                totals=totals,rows=rows)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("output",type=Path)
    args=cli.parse_args()
    report=evaluate(args.root)
    with args.output.open("x",encoding="utf8",newline="\n") as f:
        json.dump(report,f,allow_nan=False,sort_keys=True,indent=1)
        f.write("\n")
    print(report["totals"])
