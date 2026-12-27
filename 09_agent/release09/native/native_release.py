"""Offline fixture and serial headless worker. Only isolated checked copies are ever opened."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]/"intentpair09"/"native"))
from pair_base import native, need, directory, load, sha, read_copy
import pair_samples
import pair_run
import pair_verify
from arb_journal import atomic,seal

OUT=native.ROOT/"artifacts"/"release09"/"native"
CASES={
    "keyboard":("f5_1",[
        ("J2","4","I2C_SDA","EN"),
        ("R4","2","I2C_SDA",""),
        ("R5","2","I2C_SCL","")]),
    "supply2":("f10_1",[
        ("Aviation_plug","2","CAN1_H",""),
        ("U2","1","24V+","CAN1_H"),
        ("R1","2","$1N3497","")]),
    "controller":("f10_0",[
        ("R8","2","P0.1",""),
        ("R9","2","P0.2","P0.1"),
        ("C2","1","GND",""),
        ("H2","5","P1.4","")])
}


@contextmanager
def isolated():
    need(OUT==OUT.resolve(),"unexpected redirect")
    prior=native.OUT
    saved=pair_samples.CASES.copy()
    native.OUT=OUT
    pair_samples.CASES.update(CASES)
    try:
        yield
    finally:
        pair_samples.CASES.clear()
        pair_samples.CASES.update(saved)
        native.OUT=prior


def ready():
    cli=pair_samples.TrialCli(tmp=directory("check")/"cli")
    report=cli.doctor()
    need(report.get("connected") is True and report.get("versionMatch") is True,
         "editor bridge unavailable")
    native.sessions(cli)
    return cli


def supervise(job,probe):
    need(not (job/"result.json").exists(),"finished")
    root=pair_run.anchor(job,probe)[0]
    if not (job/"bound.json").exists():
        atomic(job,"bound",root)
    need(load(job/"bound.json")==root,"input changed")
    argv=[sys.executable,"-B","-X","utf8",__file__,"worker",job.name,seal(root)]
    if probe:
        argv.append("--probe")
    for _ in range(8):
        proc=subprocess.run(argv,check=False)
        if proc.returncode!=75:
            proc.check_returncode()
            need((job/"result.json").exists(),"missing terminal decision")
            return
        n=len(list(job.glob("restart*.json")))+1
        decision=load(job/f"decision{n}.json")
        need(decision["index"]==n,"restart sequence")
        atomic(job,f"restart{n}",dict(exit=75,decision=seal(decision)))
        print(job.name,"process restart",n,flush=True)
    raise ValueError("restart budget exhausted")


def run(prefix,case,probe,phase):
    job=directory(prefix+"_"+case)
    need(job.parent==OUT and job==job.resolve(),"untrusted copy destination")
    cli=ready()
    if phase=="run":
        pair_samples.inject(prefix,case)
    if phase=="confirm":
        pair_samples.confirm(job,case)
    pair_verify.grade_input(job)
    supervise(job,probe)
    native.sessions(cli)
    report=pair_verify.verify(job)
    print(json.dumps(report),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase",choices=("run","confirm","resume","worker"))
    parser.add_argument("prefix")
    parser.add_argument("case")
    parser.add_argument("--probe",action="store_true")
    args=parser.parse_args()
    with isolated():
        if args.phase=="worker":
            pair_run.evaluate(directory(args.prefix),args.probe,args.case)
        else:
            need(args.case in CASES,"not a pinned design")
            run(args.prefix,args.case,args.probe,args.phase)
