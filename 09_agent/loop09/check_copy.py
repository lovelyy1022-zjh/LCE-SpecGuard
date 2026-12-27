"""Offline diagnostics on a local EAGLE pair. No network, model or original-file edits."""
import argparse
import json
from pathlib import Path
from loop_inputs import check
from solve_design import pair
from joint_scan import gate
from reaudit import inspect_input
from cycle import confirmed,unresolved
import device_limits
import rebuild
import after_check
from review_risk import review as additional_review


def effective(before,after,edits):
    """A declaration must also correspond to an actual change on each claimed side."""
    from loop_inputs import analyze
    from cycle import ref
    from rated_guard import rated
    import re
    if not all(re.fullmatch(r"(?:(?:value|common|lost):[RC]\d+[a-zA-Z]?|open:[RC]\d+[a-zA-Z]?\.[^.]+)",s)
               for s in edits):
        return False
    prior,current=analyze(before)[1],analyze(after)[1]
    for site in edits:
        r=ref(site)
        if r not in current:
            return False
        if site.startswith("lost:"):
            if r in prior:
                return False
        elif r not in prior:
            return False
        elif site.startswith("open:"):
            pad=site.split(".",1)[1]
            if pad not in prior[r]["pads"] or prior[r]["pads"][pad][1]:
                return False
        else:
            for side in (("sch","pcb") if site.startswith("common:") else ("pcb",)):
                if rated(prior[r][side],r[0])==rated(current[r][side],r[0]):
                    return False
    return confirmed(before,after,list(edits))


def inspect(source,edited=None,edits=(),preview=None):
    data=pair(source)
    if bool(edited)!=bool(edits):
        raise ValueError("candidate and edit list must be specified together")
    result=dict(requiresHumanApproval=True,initial=inspect_input(data,{}),
                sources=device_limits.scan(data))
    trial=data
    if edited:
        trial=pair(edited)
        result["declaredDeltaValid"]=effective(data,trial,edits)
        if not result["declaredDeltaValid"] and preview is not None:
            raise ValueError("cannot extend an unverified candidate")
    sites,caution,readings=unresolved(trial)
    flags,_=after_check.review(data,trial,{})
    result.update(residual=sorted(sites),uncertain=caution,gates=flags,measurements=readings,
                  developmentAdvisories=additional_review(data,trial))
    if preview is not None:
        if preview.exists() or preview.is_symlink() or not preview.parent.is_dir():
            raise ValueError("choose a new folder with a writable parent")
        candidate,proof=rebuild.propose(trial)
        result["reconstruction"]=proof
        result["previewWritten"]=False
        if candidate is not None:
            check(confirmed(trial,candidate,["lost:"+proof["ref"]]),"unverified insertion")
            audit,_=after_check.review(trial,candidate,{})
            result["previewWarnings"]=audit
            gate.snapshot(preview,candidate)
            result["previewWritten"]=True
    return result


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("--candidate",type=Path)
    cli.add_argument("--edit",action="append",default=[])
    cli.add_argument("--preview",type=Path)
    args=cli.parse_args()
    print(json.dumps(inspect(args.source,args.candidate,args.edit,args.preview),
                     indent=2,ensure_ascii=False,allow_nan=False))
