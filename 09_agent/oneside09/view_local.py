"""Offline, copy-only inspection. No network, automatic promotion or history access."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from single_inputs import check
from solve_design import pair
from joint_scan import gate
from cycle import unresolved
import masked_residual as masked
import selective
import cf_audit


def inspect(source, candidate=None, edits=(), preview=None):
    if bool(candidate)!=bool(edits) or len(set(edits))!=len(edits):
        raise ValueError("declare every edit once, with a candidate")
    if preview is not None:
        check(not preview.exists() and not preview.is_symlink() and preview.parent.is_dir(),
              "new preview directory required")
    data=pair(source)
    state=pair(candidate) if candidate else data
    edits=list(edits)
    if candidate:
        check(selective.verified(data,state,edits),"undeclared changes")
    prior=dict(wide={},trials=[])
    proofs=selective.prove(state,prior,edits)
    scan=masked.evaluate(data,state,edits,proofs,{})
    left,hold,_=unresolved(state)
    items=selective.check_items(data,state,edits,proofs) if edits else []
    result=dict(approval="manual",unmodified=scan,proofs=proofs,individual=items,
                identities=masked.isolate(data,state,edits,proofs,scan),
                remaining=sorted(left),unresolved=hold,previewWritten=False,local=[])
    if preview is None:
        return result
    with TemporaryDirectory(dir=preview.parent) as temp:
        folder=Path(temp)
        new,ops,steps,facts,claims,landing=selective.extend(
            data,state,edits,prior,folder,proofs)
        result.update(steps=steps,proposed=ops,alarms=sorted(claims),landing=landing)
        if not ops or not selective.verified(data,new,ops):
            return result
        after=masked.evaluate(data,new,ops,facts,{})
        checked=selective.check_items(data,new,ops,facts)
        objections=masked.isolate(data,new,ops,facts,after)
        audit=cf_audit.inspect(data,new)
        result.update(rechecked=checked,after=after,afterProofs=facts,
                      afterIdentities=objections,counterfactual=audit)
        check(pair(source)==data and (not candidate or pair(candidate)==state),"input drift")
        keep=selective.select_local(data,new,ops,checked,facts,after,folder)
        result["local"]=keep
        if not all(row["ok"] for row in checked):
            return result
        preview.mkdir()
        check(gate.snapshot(preview/"proposed",new)==new,"proposal readback failed")
        if keep:
            local=pair(folder/"local")
            check(gate.snapshot(preview/"local",local)==local,"local readback failed")
        result["previewWritten"]=True
    return result


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("--candidate",type=Path)
    cli.add_argument("--edit",action="append",default=[])
    cli.add_argument("--preview",type=Path)
    print(json.dumps(inspect(**vars(cli.parse_args())),ensure_ascii=False,indent=2,allow_nan=False))
