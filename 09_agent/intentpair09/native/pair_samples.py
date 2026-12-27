"""Development labels only. Do not import from the repair engine."""
import argparse

from pair_base import (paired,native,directory,read_copy,sha,checked,need,clone,load,
                       save,editor,COMMON,READ,fixture)
from loop_inject import loop,source as prior_source,TrialCli
from limit_fixture import limits
from limit_public import source as earlier_source

CASES={
    "buck":("f10_1",[
        ("CN2","1","CAN1_L","CAN1_H"),
        ("CN3","2","CAN1_H",""),
        ("CN5","1","CAN2_L","")]),
    "supply":("f10_1",[
        ("Aviation_plug","2","CAN1_H","24V+"),
        ("U2","1","24V+",""),
        ("R1","2","$1N3497","")]),
    "mcu":("f10_0",[
        ("R8","2","P0.1","P0.2"),
        ("R9","2","P0.2",""),
        ("C2","1","GND",""),
        ("H2","5","P1.4","")]),
    "keys":("f5_1",[
        ("J2","4","I2C_SDA",""),
        ("R4","2","I2C_SDA",""),
        ("R5","2","I2C_SCL","")])
}


def upstream(case,fetch=False):
    key=CASES[case][0]
    # Explicit downloads use fresh storage only. Existing upstream archives
    # are read with their original per-file checks and never written.
    loader,scope=(earlier_source,limits) if key=="f5_1" else (prior_source,loop)
    if not fetch:
        with scope():
            try:
                return loader(key)
            except FileNotFoundError:
                pass
    with paired():
        return loader(key,fetch)


def defects(case):
    return [dict(ref=r,pin=p,old=old,new=new) for r,p,old,new in CASES[case][1]]


SCREEN=COMMON+r"""
await onBoard();
await guard();
const live=await eda.pcb_PrimitiveComponent.getAll();
const report=[];
for(const op of A.ops){
 const part=one(live,op.ref);
 const pins=(await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(part.primitiveId))
  .filter(p=>String(p.getState_PadNumber())===op.pin);
 report.push({locked:!!part.primitiveLock,pins:pins.length,
              matches:pins.length===1&&(pins[0].getState_Net()||"")===op.old});
}
return report;
"""


def screen(prefix,case):
    """Read-only repeat of the pin predicates. No write method is called."""
    data=upstream(case)
    job=directory(prefix+"_"+case)
    job.mkdir(parents=True)
    file=clone(job,data)
    cli=TrialCli(tmp=job/"cli")
    with editor(cli,file) as call:
        rows=call("preflight",SCREEN,ops=defects(case))
    need(upstream(case)==data and len(rows)==len(defects(case)),"screen drift")
    save(job/"screen.json",dict(case=case,source=sha(data),rows=rows,
                                 copy=checked(file),closed=True))
    print(job.name,rows,flush=True)


INJECT=COMMON+fixture.MODIFY+r"""
const original=await state();
const live=await eda.pcb_PrimitiveComponent.getAll();
for(const op of A.ops){
 const part=one(live,op.ref);
 const pins=(await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(part.primitiveId))
  .filter(p=>String(p.getState_PadNumber())===op.pin);
 if(part.primitiveLock||pins.length!==1||(pins[0].getState_Net()||"")!==op.old)
  throw Error("unexpected pin");
 const attrs=one(original.attrs,op.ref);
 const row=original.sch.netlist.rows.filter(
  x=>x.designator===op.ref&&String(x.pinNumber)===op.pin);
 if(row.length!==1||row[0].net!==op.old||!attrs.uniqueId||attrs.uniqueId!==row[0].uniqueId)
  throw Error("unconfirmed cross-domain target");
 if(op.new&&!original.pcb.netNames.includes(op.new))throw Error("unknown network");
}
for(const op of A.ops)await alter(null,op);
return {original,missing:await state(),sheets:schemas[0].page.length};
"""


def inject(prefix,case):
    data=upstream(case)
    job=directory(prefix+"_"+case)
    job.mkdir(parents=True)
    cli=TrialCli(tmp=job/"cli")
    file=clone(job,data)
    print(job.name,"inject",flush=True)
    with editor(cli,file) as call:
        states=call("inject_group",INJECT,ops=defects(case))
    save(job/"injection.json",states)
    mark=checked(file)
    save(job/"written.json",dict(source=sha(data),case=case,file=mark))
    print(job.name,"confirm",flush=True)
    confirm(job,case)


def confirm(job,case):
    receipt=load(job/"written.json")
    need(receipt["case"]==case and sha(upstream(case))==receipt["source"],"different source")
    need(not (job/"input.json").exists(),"already confirmed")
    file=clone(job,read_copy(job,receipt["file"]))
    cli=TrialCli(tmp=job/"cli")
    with editor(cli,file) as call:
        opened=call("confirm_group",READ)
    read_copy(job,receipt["file"])
    need(sha(upstream(case))==receipt["source"],"changed source")
    save(job/"confirmed.json",opened)
    save(job/"fixture.json",dict(case=case,confirmed=checked(file),closed=True))
    save(job/"input.json",receipt["file"])
    print(job.name,"confirmed",len(opened["pcb"]["components"]),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("prefix")
    parser.add_argument("case",choices=CASES)
    parser.add_argument("--fetch",action="store_true")
    parser.add_argument("--confirm",action="store_true")
    parser.add_argument("--preflight",action="store_true")
    args=parser.parse_args()
    with paired():
        if args.fetch:
            upstream(args.case,True)
        elif args.preflight:
            screen(args.prefix,args.case)
        elif args.confirm:
            confirm(directory(args.prefix+"_"+args.case),args.case)
        else:
            inject(args.prefix,args.case)
