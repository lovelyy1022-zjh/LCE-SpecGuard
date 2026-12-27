"""PCB-only fallback for projects whose schematic and PCB identities do not match."""
import argparse
import sys
from loop_inject import (loop,directory,need,load,save,clone,read_copy,sha,
                         native,source,editor,TrialCli,checked,HERE)
sys.path.insert(0,str(HERE.parents[1]/"reblind09"/"native"))
from traces import select,diagnose,EDIT
from verify_trace import accepted,same_protected,normalized

CHANGE=EDIT.replace("schemas.length || pcbs.length!==2","pcbs.length!==1").replace(
    "const planned=A.byId[doc.uuid];","const planned=A.items;")
need("A.items" in CHANGE and "pcbs.length!==1" in CHANGE,"bad trace adapter")


def single(record):
    board,=record["boards"]
    return board


def run(name,pilot,key):
    folder=directory(name)
    original=load(directory(pilot)/"injection.json")
    need(original.get("unsupported") and original["layout"]["boards"]==1,"use linked pins")
    baseline=original["original"]
    selected=select(baseline["pcb"])
    need(not diagnose(baseline),"baseline action")
    data=source(key)
    folder.mkdir(parents=True)
    cli=TrialCli(tmp=folder/"cli")
    print(name,"cut",len(selected),flush=True)
    first=clone(folder,data)
    with editor(cli,first) as call:
        clean=single(call("intact",native.SURVEY))
        same_protected(clean,baseline)
        need(normalized(clean["pcb"]["lines"])==normalized(baseline["pcb"]["lines"]),
             "new copy differs")
        need(not diagnose(clean) and select(clean["pcb"])==selected,"changed selection")
        damage=single(call("cut",CHANGE,items=selected,breaks=True))
    mark=checked(first)
    save(folder/"damage.json",damage)
    save(folder/"baseline.json",clean)
    print(name,"reopen and repair",flush=True)
    second=clone(folder,read_copy(folder,mark))
    with editor(cli,second) as call:
        confirmed=single(call("reopen",native.SURVEY))
        plan=diagnose(confirmed)
        need(plan,"missing trace proposal")
        repaired=single(call("repair",CHANGE,items=plan,breaks=False))
    save(folder/"confirmed.json",confirmed)
    save(folder/"repaired.json",repaired)
    stage=checked(second)
    print(name,"grade",flush=True)
    third=clone(folder,read_copy(folder,stage))
    with editor(cli,third) as call:
        final=single(call("final",native.SURVEY))
    save(folder/"final.json",final)
    need(source(key)==data,"source drift")
    save(folder/"receipt.json",dict(key=key,source=sha(data),closed=True,
                                   marks=[mark,stage,checked(third)]))
    print(verify(folder),flush=True)


def verify(folder):
    note=load(folder/"receipt.json")
    need(note["closed"] and note["source"]==sha(source(note["key"])),"receipt drift")
    need(len(note["marks"])==3,"incomplete trial")
    for mark in note["marks"]:
        read_copy(folder,mark)
    stages=[load(folder/(k+".json")) for k in ("baseline","damage","confirmed","repaired","final")]
    need(len({s["uuid"] for s in stages})==1,"different document")
    return accepted(*stages,select(stages[0]["pcb"]),diagnose(stages[2]))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("name")
    p.add_argument("pilot")
    p.add_argument("key")
    a=p.parse_args()
    with loop():
        run(a.name,a.pilot,a.key)
