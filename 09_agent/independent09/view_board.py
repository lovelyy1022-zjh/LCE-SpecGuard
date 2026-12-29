"""Offline inspection of an isolated EAGLE pair, optionally with a registered assembly bundle."""
import argparse
from pathlib import Path
import json
from tempfile import TemporaryDirectory

from trial_inputs import check,read
from trial_run import prepare_case
from solve_design import pair
from joint_release import verified
from joint_scan import gate
from reaudit import inspect_input,verify_delta
import new_geometry
import independent_scan
from supply import supply_scan


def inspect(source,output=None,board=None,evidence=None):
    source=Path(source).resolve(strict=True)
    check(bool(board)==bool(evidence),"provide both board and evidence")
    if output is not None:
        output=Path(output)
        check(output.parent.is_dir() and not output.is_symlink() and not output.exists()
              and not output.resolve().is_relative_to(source),"fresh separate destination required")
        if evidence:
            check(not output.resolve().is_relative_to(Path(evidence).resolve()),"separate evidence required")
    data=pair(source)
    with TemporaryDirectory(dir=output.parent if output else None) as work:
        work=Path(work)
        bundle=supply_scan.load_bundle(evidence,board) if board else None
        supply=supply_scan.inspect(data,bundle)
        fixed=supply_scan.repair(data,bundle,work/"procurement") if bundle else []
        start=read(work/"procurement") if fixed else data
        probe=inspect_input(start,{})
        prior=dict(wide={},sites=probe["sites"],candidate=False,preview=[],pending=[],trials=[])
        case=prepare_case(start,prior,work,work/"physics")
        trial=case["C"]
        plan=trial["plan"]
        report=dict(approval="manual",modelCalled=False,sites=plan["claims"],edits=plan["edits"],
                    advice=trial["suggestions"],initial=independent_scan.census(data,{}),
                    procurement=supply,procurementEdits=fixed,entry=case["entry"],exit=case["exit"],
                    remaining=plan["barriers"],local=trial["local"],gap=trial["landing"],
                    extension=case["extension"],copies=[])
        candidates={"procurement":start} if fixed else {}
        if trial["local"]:
            local=read(work/"joint/local")
            check(verified(start,local,trial["local"]),"local inverse mismatch")
            candidates["local"]=local
        if plan["preview"]:
            current=read(work/"current")
            if case["extension"]["materialized"]:
                prefix=read(work/"joint/selected") if case["A"]["plan"]["preview"] else start
                check(new_geometry.verified(prefix,current) and not verify_delta(start,current,plan["edits"]),
                      "geometry inverse mismatch")
            else:
                check(verified(start,current,plan["edits"]),"candidate inverse mismatch")
            candidates["selected"]=current
        check(pair(source)==data,"source drift")
        if output:
            output.mkdir()
            for name,state in candidates.items():
                check(gate.snapshot(output/name,state)==state,"copy mismatch")
                report["copies"].append(name)
            check(pair(source)==data,"source changed")
            with (output/"manual.json").open("x",encoding="utf8") as f:
                json.dump(report,f,ensure_ascii=False,indent=2,allow_nan=False)
        return report


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    cli.add_argument("source",type=Path)
    cli.add_argument("--preview",dest="output",type=Path)
    cli.add_argument("--board")
    cli.add_argument("--evidence",type=Path)
    print(json.dumps(inspect(**vars(cli.parse_args())),
                     ensure_ascii=False,indent=2,allow_nan=False))
