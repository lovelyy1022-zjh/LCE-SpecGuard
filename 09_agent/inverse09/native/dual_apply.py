"""Repair a disposable clone from the verified dual-domain challenge."""
import argparse

from dual_fixture import (INDEX, COMMON, native, checked, editor, directory, clone, load, save,
                          read_copy, need)
from dual_plan import parts_list, infer


REBUILD = COMMON + r"""
const result={created:[],placed:[]};
const build=async()=>{
  await openDoc(page.uuid);
  const devices=await eda.sch_PrimitiveComponent.getAll("part");
  await onBoard();
  const placed=await eda.pcb_PrimitiveComponent.getAll();
  for(const plan of A.plan){
    if(devices.some(d=>d.designator===plan.ref)||placed.some(d=>d.designator===plan.ref))
      throw Error("duplicate before write");
    const donor=one(devices,plan.peer);
    const donorPcb=one(placed,plan.peer);
    if(donor.component?.name!==plan.part||donor.footprint?.name!==plan.footprint||
       donor.otherProperty?.Value!==plan.value||donorPcb.footprint?.name!==plan.footprint)
      throw Error("template mismatch");
    const device=donor.component;
    const libraryUuid=device.libraryUuid||donorPcb.component?.libraryUuid;
    const [x,y,rotation]=plan.schematic;
    await guard();
    if(!libraryUuid||!device.uuid)throw Error("missing project device");
    must(await eda.sch_SourcePrimitiveComponent.add({...id,libraryUuid,name:plan.part,
        x,y,rotation,mirror:false,designator:plan.ref,properties:{Value:plan.value}}),"add symbol");
    result.created.push(plan.ref);
  }
  await sync();
  const now=await sch();
  for(const p of A.plan){
    const row=one(now.components,p.ref);
    if(row.componentName!==p.part||row.value!==p.value||row.footprint!==p.footprint)
      throw Error("symbol identity");
  }
  const netlist=JSON.parse(await eda.sch_Netlist.getNetlist());
  current=null;
  await onBoard();
  if(A.whole && !await eda.pcb_Document.importChanges(undefined,true))throw Error("import changes");
  for(const p of A.plan){
    const [x,y,rotation]=p.pcb;
    await guard();
    const api=eda.pcb_PrimitiveComponent;
    if(A.whole){
      const comp=one(await api.getAll(),p.ref);
      if(!await api.modify(comp.primitiveId,{x,y,rotation,layer:p.layer}))throw Error("place footprint");
    }else{
      const symbol=one(now.components,p.ref);
      const uid=symbol.uniqueId;
      const entry=netlist.components[uid];
      const template=one(placed,p.peer);
      const src=one(devices,p.peer);
      const libraryUuid=netlist.projectId||template.component.libraryUuid;
      const uuid=entry?.props?.Device||src.component.uuid;
      if(!uid||!libraryUuid||!uuid)throw Error("missing local reference");
      const fresh=await api.create({libraryUuid,uuid},p.layer,x,y,rotation,false);
      if(!fresh?.primitiveId)throw Error("local footprint creation");
      if(!await api.modify(fresh.primitiveId,{designator:p.ref,uniqueId:uid,
          otherProperty:{...template.otherProperty,Value:p.value}}))throw Error("identity");
      const pins=await api.getAllPinsByPrimitiveId(fresh.primitiveId);
      if(pins?.length!==2)throw Error("missing pins");
      for(const pin of pins){
        const number=String(pin.getState_PadNumber());
        const net=p.nets[number];
        if(!net||!now.netlist.rows.some(r=>r.designator===p.ref&&String(r.pinNumber)===number&&r.net===net))
          throw Error("pin net conflict");
        const update=pin.toAsync();
        update.setState_Net(net);
        await update.done();
      }
    }
    result.placed.push(p.ref);
  }
  result.fills=await fill();
};
try{
  await build();
}catch(e){
  result.failure=String(e.message||e).slice(0,320);
}
result.after=await state();
return result;
"""


def attempt(case, trial_name, partial=False, whole=False):
    trial = native.isolate(case/directory(trial_name).name)
    source = load(case/"fixture.json")
    data = read_copy(case,source["input"])
    evidence = parts_list(load(case/"injection.json")["original"])
    measured = load(case/"confirmed.json")
    plan = infer(evidence, measured)
    need(plan and {p["ref"] for p in plan}==set(source["refs"]),"unverified scope")
    need(not partial or len(plan)>1, "no negative control")
    trial.mkdir()
    save(trial/"manifest.json",evidence)
    save(trial/"plan.json",plan)
    cli = native.LcedaCli(tmp=trial/"cli")
    need(native.source(cli,INDEX)[1]==source["archive"],"source drift")
    path = clone(trial,data)
    print(trial_name, "build",len(plan),flush=True)
    with editor(cli,path) as call:
        result = call("add_both",REBUILD,plan=plan[:1] if partial else plan,whole=whole)
    save(trial/"result.json",result)
    print(trial_name,"native",len(result["created"]),len(result["placed"]),
          "error" if result.get("failure") else "saved",flush=True)
    with editor(cli,path) as call:
        reopened = call("open_again",COMMON+"return await state();")
    save(trial/"reopened.json",reopened)
    need(data==read_copy(case,source["input"]) and native.source(cli,INDEX)[1]==source["archive"],
         "input changed")
    save(trial/"receipt.json",dict(partial=partial,whole=whole,file=checked(path),
                                   sessionsClosed=True, inputUnchanged=True, archiveUnchanged=True))
    print(trial_name,"reopened",reopened["pcb"]["counts"]["components"],
          reopened["drc"]["detailed"]["totalCount"],reopened["erc"]["totalCount"],flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("job")
    p.add_argument("trial")
    p.add_argument("--partial",action="store_true")
    p.add_argument("--whole",action="store_true",help="negative control: import all changes")
    args=p.parse_args()
    attempt(directory(args.job),args.trial,args.partial,args.whole)
