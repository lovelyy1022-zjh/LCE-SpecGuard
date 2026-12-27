"""Read a local EAGLE pair, inspect a repair or build a separate placement preview."""
import argparse
from pathlib import Path
import json
import math
from pair_inputs import analyze, check
from solve_design import pair
from joint_scan import gate
from rated_guard import rated
import circuit_pair
import coupled
import cf_audit
import thru
from cycle import ref,unresolved


def validate(before,after,sites):
    if not sites or not coupled.valid(before,after,sites):
        return False
    old,current=analyze(before)[1],analyze(after)[1]
    for site in sites:
        name=ref(site)
        if site.startswith("lost:"):
            if name in old:
                return False
        elif site.startswith("open:"):
            if old[name]["pads"][site.split(".",1)[1]][1]:
                return False
        else:
            sides=("pcb","sch") if site.startswith("common:") else ("pcb",)
            for side in sides:
                if rated(old[name][side],name[0])==rated(current[name][side],name[0]):
                    return False
    return True


def inspect(source,candidate=None,edits=(),preview=None,nominal=None):
    if bool(candidate)!=bool(edits):
        raise ValueError("supply candidate and edits together")
    if nominal is not None and (not preview or not math.isfinite(nominal) or nominal<=0):
        raise ValueError("preview nominal must be finite and positive")
    original=pair(source)
    state=pair(candidate) if candidate else original
    if candidate:
        check(validate(original,state,list(edits)),"unverified delta")
    empty={"wide":{},"trials":[]}
    sites,hold,_=unresolved(state)
    holes=thru.scan(state)
    out=dict(approval="manual",remaining=sorted(sites),unresolved=hold,drilled=holes,
             joint=circuit_pair.assignments(state,empty),audit=cf_audit.inspect(original,state))
    if preview:
        check(not preview.exists() and not preview.is_symlink() and preview.parent.is_dir(),"new path required")
        if nominal is not None:
            check(len(holes)==1,"expected one drilled landing")
            new,info=thru.propose(state,{holes[0]["kind"]:nominal})
        else:
            new,info,_=coupled.landing(state,empty,holes)
        out.update(previewWritten=False,proposal=info)
        if new:
            change="lost:"+info["ref"]
            check(validate(state,new,[change]),"invalid insert")
            check(validate(original,new,list(edits)+[change]),"combined changes")
            saved=gate.snapshot(preview,new)
            check(saved==new,"write mismatch")
            out.update(previewWritten=True,previewAudit=cf_audit.inspect(original,saved))
    return out


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path)
    p.add_argument("--candidate",type=Path)
    p.add_argument("--edit",action="append",default=[])
    p.add_argument("--preview",type=Path)
    p.add_argument("--nominal",type=float,help="preview only, ohms or pF")
    args=p.parse_args()
    print(json.dumps(inspect(args.source,args.candidate,args.edit,args.preview,args.nominal),
                     ensure_ascii=False,indent=2,allow_nan=False))
