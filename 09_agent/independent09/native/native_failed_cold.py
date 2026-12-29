"""Supplemental cold reads of stopped trials. Never retry an edit or grant release."""
from native_batch import OUT,native,ready,need,atomic,editor,clone,native_record,directory
from pair_base import READ,read_copy,load


def path_for(job):
    # Select the single original writer's copy. Never guess between attempts.
    trials=list(job.glob("SpecGuard-Copy-*/*.eprj2"))
    need(len(trials)==1,"ambiguous stopped trial")
    return trials[0]


def read_after_stop():
    need(OUT==OUT.resolve(),"unexpected output redirection")
    native.OUT=OUT
    cli=ready()
    job=directory("b1_fresh4")/"retry1"
    need((job/"bound.json").is_file() and not (job/"write.json").exists()
         and not (job.parent/"result.json").exists(),"not the stopped transaction")
    candidate=path_for(job)
    src=native_record(candidate)
    after=directory("forensic4")
    after.mkdir()
    copy=clone(after,read_copy(job,src))
    print("read-only cold verification",flush=True)
    with editor(cli,copy) as call:
        state=call("forensic_board",READ)
    native.sessions(cli)
    atomic(after,"verification",dict(candidate=src,snapshot=state,handle=native_record(copy),
                                    accepted=False,release=False))
    need(src==native_record(candidate),"source changed during verification")


def read_nominal():
    need(OUT==OUT.resolve(),"output redirect")
    native.OUT=OUT
    cli=ready()
    job=directory("assembly1")
    need(not (job/"result.json").exists(),"trial already accepted")
    src=load(job/"mutation.json")["handle"]
    after=directory("forensicBOM")
    after.mkdir()
    copy=clone(after,read_copy(job,src))
    print("read-only nominal verification",flush=True)
    with editor(cli,copy) as call:
        state=call("forensic_nominal",READ)
    native.sessions(cli)
    atomic(after,"verification",dict(candidate=src,snapshot=state,handle=native_record(copy),
                                    accepted=False,release=False))
    read_copy(job,src)


if __name__=="__main__":
    read_after_stop()
    read_nominal()
