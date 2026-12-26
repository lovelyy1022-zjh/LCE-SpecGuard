"""Fixed cases in disposable, hash-pinned demo clones. Never run against user designs."""
import argparse
from contextlib import contextmanager
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]/"roles09"/"native"))
from role_fixture import (native, load, save, directory, checked, read_copy, need, sha,
                          clone, editor, COMMON, OMIT)

# index, simultaneous omission, value changed on both documents, new value, PCB pin removed
CASES = {
    "paired": (3, "C3", "R1", "100k", "R3", "2"),
    "isolated": (3, "R2", "R3", "10k", "C4", "1"),
    "polar": (3, "C5", "C3", "1nF", "R6", "1"),
    "resistor": (3, "R11", "R7", "1k", "C3", "2"),
    "connector": (1, "U3", None, None, None, None),
}


@contextmanager
def zone():
    prior = native.OUT
    native.OUT = native.ROOT/"artifacts"/"rescan-native"
    try:
        yield
    finally:
        native.OUT = prior


MODIFY = r"""
const alter=async(wrong,open)=>{
  await guard();
  if(wrong){
    const c=one((await sch()).components,wrong.ref);
    current=null;
    if(c.value!==wrong.old)throw Error("schematic value drift");
    await guard();
    must(await eda.sch_SourcePrimitiveComponent.update({...id,primitiveId:c.primitiveId,
      properties:{Value:wrong.new}}),"set value");
    await sync();
    await onBoard();
    const api=eda.pcb_PrimitiveComponent;
    const b=one(await api.getAll(),wrong.ref);
    if(b.primitiveLock||b.otherProperty?.Value!==wrong.old)throw Error("pcb value drift");
    if(!await api.modify(b.primitiveId,{otherProperty:{...b.otherProperty,Value:wrong.new}}))
      throw Error("set pcb attribute");
    await persist();
  }
  if(open){
    await onBoard();
    const api=eda.pcb_PrimitiveComponent;
    const b=one(await api.getAll(),open.ref);
    const pins=(await api.getAllPinsByPrimitiveId(b.primitiveId))
       .filter(x=>String(x.getState_PadNumber())===open.pin);
    if(b.primitiveLock||pins.length!==1||(pins[0].getState_Net()||"")!==open.old)
      throw Error("unexpected pin");
    await guard();
    const update=pins[0].toAsync();
    update.setState_Net(open.new);
    await update.done();
    await persist();
  }
};
"""

INJECT = OMIT.split("const cutFills=")[0] + MODIFY + r"""
let wrong=null,open=null;
if(A.wrong){
  wrong={ref:A.wrong,old:one(original.sch.components,A.wrong).value,new:A.value};
  const rows=original.sch.netlist.rows.filter(x=>x.designator===A.open&&String(x.pinNumber)===A.pin);
  if(!wrong.old||wrong.old===wrong.new||rows.length!==1||!rows[0].net)throw Error("fixture");
  open={ref:A.open,pin:A.pin,old:rows[0].net,new:""};
  await alter(wrong,open);
}
const cutFills=await fill();
const missing=await state();
return {original,missing,fills,cutFills,wrong,open};
"""


def inject(name,case):
    index,lost,wrong,value,detached,pin=CASES[case]
    job=directory(name)
    job.mkdir(parents=True)
    cli=native.LcedaCli(tmp=job/"cli")
    data,archive=native.source(cli,index)
    file=clone(job,data)
    print(name,"start",flush=True)
    with editor(cli,file) as call:
        result=call("omit_and_alter",INJECT,refs=[lost],wrong=wrong,value=value,
                    open=detached,pin=pin)
    save(job/"injection.json",result)
    frozen=checked(file)
    confirm=clone(job,read_copy(job,frozen))
    print(name,"confirm",flush=True)
    with editor(cli,confirm) as call:
        state=call("check_injection",COMMON+"return await state();")
    save(job/"confirmed.json",state)
    need(native.source(cli,index)[1]==archive and checked(file)==frozen,"input drift")
    save(job/"fixture.json",dict(case=case,archive=archive,original=sha(data),
                                  confirmed=checked(confirm),input=frozen,sessionsClosed=True))
    save(job/"input.json",frozen)
    print(name,"confirmed",len(state["pcb"]["components"]),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("prefix")
    p.add_argument("cases",nargs="+",choices=CASES)
    a=p.parse_args()
    with zone():
        for case in a.cases:
            inject(a.prefix+"_"+case,case)
