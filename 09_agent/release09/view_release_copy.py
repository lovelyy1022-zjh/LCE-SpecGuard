"""Preview on a fresh EAGLE copy. No paid requests, promotion or in-place edits."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from release_inputs import check,read
from release_run import prepare_case
from joint_release import verified
from solve_design import pair
from reaudit import inspect_input
from joint_scan import gate


def inspect(source, output=None):
    source=Path(source)
    if output is not None:
        output=Path(output)
        check(output.parent.is_dir() and not output.is_symlink() and not output.exists()
              and not output.resolve().is_relative_to(source.resolve()),"fresh separate destination required")
    data=pair(source)
    probe=inspect_input(data,{})
    prior=dict(wide={},sites=probe["sites"],candidate=False,preview=[],pending=[],trials=[])
    with TemporaryDirectory(dir=output.parent if output else None) as work:
        work=Path(work)
        trial=prepare_case(data,prior,work,work/"physics")["C"]
        plan=trial["plan"]
        report=dict(approval="manual",modelCalled=False,sites=plan["claims"],edits=plan["edits"],
                    unmodified=trial["scan"]["scanned"],order=trial["originalOrder"],
                    notes=trial["arbitration"],remaining=plan["barriers"],local=trial["local"],
                    items=trial["individual"],gap=trial["landing"],copies=[])
        candidates={}
        for name,ops in (("local",trial["local"]),("selected",plan["edits"])):
            if not ops:
                continue
            state=read(work/"joint"/name)
            check(verified(data,state,ops),"candidate did not invert")
            candidates[name]=state
        check(pair(source)==data,"source changed during inspection")
        if output and candidates:
            # A directory created exclusively for this result. Never overwrite an existing one.
            output.mkdir()
            for label,state in candidates.items():
                check(gate.snapshot(output/label,state)==state,"readback drift")
                report["copies"].append(label)
            with (output/"manual.json").open("x",encoding="utf8") as f:
                json.dump(report,f,ensure_ascii=False,indent=2,allow_nan=False)
        return report


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    cli.add_argument("source",type=Path)
    cli.add_argument("--preview",type=Path)
    args=cli.parse_args()
    print(json.dumps(inspect(args.source,args.preview),ensure_ascii=False,indent=2,allow_nan=False))
