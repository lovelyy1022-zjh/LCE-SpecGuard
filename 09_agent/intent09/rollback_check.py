"""Deliberately reject the first route on a disposable clone of a validated test result."""
from native_intent import (Path,read,tree,need,LcedaCli,clone,Copy,record,normalized,revert,
                           reroute,validate,pack,sys)


def exercise(src,trial,out):
    validate(src,trial)
    folder,=list((trial/"job").glob("SpecGuard-Copy-*"))
    design=folder/(folder.name+".eprj3")
    need(not out.exists() and trial not in out.parents and src.parent not in out.parents,"unsafe output")
    cli=LcedaCli(tmp=out/"calls")
    need(all(s["status"]=="closed" for s in cli.list_sessions()),"isolation")
    doc=clone(design,out/"job")
    s=cli.open(doc)
    try:
        tk=Copy(s,cli)
        tk.bind(doc)
        pcb=tk.pcb_read()
        for k in ("components","lines","vias","pads","outline","netNames"):
            need(normalized(pcb[k])==normalized(read(trial,"again/pcb")[k]),"clone drift")
        revert(tk,out,read(trial,"gap/pcb"),read(trial,"routed/route"))
        drc=record(out,"rejected",tk.drc_check())
        need(drc["detailed"]["totalCount"]==2,"rollback not observed")
        reroute(tk,out/"retry")
        need(read(out,"retry/drc")["gatePassed"],"retry failed")
    finally:
        cli.close(s)
        need(tree(design.parent)==read(out,"job/original"),"test source drift")
        need(tree(src.parent)==read(trial,"job/original"),"original drift")
    return record(out,"summary",dict(rollbackMatched=True,retryPassed=True,sourceUnchanged=True))


if __name__=="__main__":
    print(pack(exercise(*(Path(x).resolve() for x in sys.argv[1:]))).decode())
