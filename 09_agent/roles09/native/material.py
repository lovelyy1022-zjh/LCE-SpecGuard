"""Capture stored copper only from a byte-matched damaged copy for one-anchor review."""
import argparse
from role_fixture import (directory,native,load,read_copy,checked,clone,editor,need,save,sha)
from dual_audit import CAPTURE

CAPTURE_BOUNDS=CAPTURE.replace("return {pins,layers,",r"""
const envelopes=[];
for(const p of currentParts){
  let bbox=null;
  try{bbox=await eda.pcb_Primitive.getPrimitivesBBox([p.primitiveId]);}catch(_){}
  envelopes.push({designator:p.designator,x:p.x,y:p.y,bbox});
}
return {pins,envelopes,layers,""")

def capture(name):
    job=directory(name)
    folder=native.isolate(job/"material")
    folder.mkdir()
    handle=load(job/"input.json")
    data=read_copy(job,handle)
    file=clone(folder,data)
    need(checked(file)["sha"]==sha(data),"wrong clone")
    cli=native.LcedaCli(tmp=folder/"cli")
    print("capture damaged fill",flush=True)
    with editor(cli,file) as call:
        result=call("visible_fill",CAPTURE_BOUNDS,refs=[],baseline=False)
    need(data==read_copy(job,handle),"fault changed")
    save(folder/"observed.json",result)
    save(folder/"receipt.json",dict(inputHash=sha(data),file=checked(file),sessionsClosed=True))
    print("fill groups",len(result["copper"]),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("job")
    capture(p.parse_args().job)
