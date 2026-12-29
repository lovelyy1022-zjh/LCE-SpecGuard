"""New clones of immutable on-disk damaged inputs. Never load a prior proposal."""
import sys
from replay_capture import (native,ready,directory,CASES,prior,read_copy,clone,
                            native_record,atomic,sha,load,need,OUT,trial_root)
from replay_worker import repair


def archive(case):
    with prior():
        if case=="values":
            base=directory("assembly1")
            mark=load(base/"injection.json")["handle"]
        else:
            base=directory("b1_"+CASES[case])
            mark=load(base/"blind.json")
        return read_copy(base,mark)


def activate():
    trial_root()
    native.OUT=directory("savedReplay")
    native.OUT.mkdir(exist_ok=True)


def replay(case):
    need(case in CASES,"unknown case")
    job=directory(case)
    damaged=archive(case)
    job.mkdir()
    path=clone(job,damaged)
    atomic(job,"input",native_record(path))
    need(sha(damaged)==sha(read_copy(job,load(job/"input.json"))),"not a byte clone")
    repair(case)


if __name__=="__main__":
    activate()
    cli=ready()
    for case in sys.argv[1:]:
        replay(case)
        native.sessions(cli)
