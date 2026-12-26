"""One local repair transaction, with a single targeted copper retry and copy rollback."""
import argparse
import json

from dual_fixture import native, directory, start, save, need
from dual_apply import attempt
from dual_grade import assess, recover
from dual_refresh import reflow


def run(name, refs):
    start(name,refs)
    job=directory(name)
    trial=job/"local"
    attempt(job,"local")
    initial=assess(job,trial)
    summary=initial
    if not initial["accepted"] and initial["reasons"]==["native DRC changed"]:
        retry=job/"reflow"
        try:
            reflow(job,trial,retry)
        except ValueError:
            # Unsupported residuals are rejected. Never publish the earlier attempt.
            recover(job,trial)
            raise
        trial=retry
        summary=assess(job,trial)
    if not summary["accepted"]:
        recover(job,trial)
        summary=assess(job,trial)
        need(summary.get("recoveryConfirmed"),"rollback check")
    else:
        receipt=native.load(trial/"receipt.json")
        save(job/"accepted.json",dict(trial=trial.name,project=receipt["file"]))
    return summary


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("refs",nargs="+")
    opts=parser.parse_args()
    result=run(opts.name,opts.refs)
    print(json.dumps(result))
    if not result["accepted"]:
        raise SystemExit(2)
