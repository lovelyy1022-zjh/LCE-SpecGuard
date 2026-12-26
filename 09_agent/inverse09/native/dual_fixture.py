"""Opt-in editor work on one hash-pinned application sample. No personal project paths."""
import argparse
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
# Use a private module instance to keep the older suite's output location unchanged.
spec = spec_from_file_location("_inverse_samples", HERE.parents[1]/"reblind09"/"native"/"samples.py")
native = module_from_spec(spec)
spec.loader.exec_module(native)
native.OUT = native.ROOT/"artifacts"/"inverse-native"
load, save, sha, need = native.load, native.save, native.sha, native.need
directory, clone, editor = native.directory, native.clone, native.editor
js = native.js_ops
INDEX = 3


def read_copy(job, mark):
    label = mark["name"]
    need(re.fullmatch("SpecGuard-Copy-[a-f0-9]{12}", label), "unknown file")
    path = native.isolate(job/label/(label+".eprj2"))
    data = path.read_bytes()
    need(sha(data) == mark["sha"], "project file changed")
    return data


def checked(path):
    wal = path.with_suffix(".eprj2-wal")
    need(not wal.exists() or wal.stat().st_size == 0, "pending database write")
    return dict(name=path.stem, sha=sha(path.read_bytes()))


COMMON = "\n".join(f"const {name}=async()=>{{\n{code}\n}};" for name, code in
                    (("sch",js.SCH_READ),("erc",js.ERC))) + r"""
while((!schemas.length || !schemas[0].page?.length) && Date.now()<deadline){
  await new Promise(r=>setTimeout(r,200));
  schemas=await eda.dmt_Schematic.getAllSchematicsInfo();
}
if(schemas.length!==1||schemas[0].page?.length!==1||pcbs.length!==1)throw Error("wrong fixture");
const page=schemas[0].page[0];
Object.assign(A,{pageUuid:page.uuid,schematicName:schemas[0].name,pageName:page.name,pcbUuid:pcbs[0].uuid});
const id={projectId:A.projectId,schematicName:A.schematicName,pageName:A.pageName};
const sync=async()=>{
  const b=await barriers(A.projectId);
  if(!b.persist?.ok||!b.consistent?.ok)throw Error("schematic barrier");
};
const one=(all,ref)=>{
  const rows=all.filter(x=>x.designator===ref);
  if(rows.length!==1)throw Error("ambiguous component");
  return rows[0];
};
const fill=async()=>{
  await onBoard();
  await guard();
  const regions=await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
  await persist();
  return regions.length;
};
const state=async()=>{
  await guard();
  const s=await sch();
  const sc=(await eda.sch_PrimitiveComponent.getAll('part')).map(c=>({
    designator:c.designator,device:c.component,symbol:c.symbol,footprint:c.footprint
  }));
  const e=await erc();
  current=null;
  const pcb=await board();
  const attrs=(await eda.pcb_PrimitiveComponent.getAll()).map(c=>({
    designator:c.designator,device:c.component,uniqueId:c.uniqueId,
    footprint:c.footprint,value:c.otherProperty?.Value??null
  }));
  const pours=(await eda.pcb_PrimitivePour.getAll()).map(x=>({
      primitiveId:x.primitiveId,layer:x.layer,net:x.net
  }));
  return {sch:s,sc,pcb,attrs,pours,erc:e,drc:await drc()};
};
"""


INJECT = COMMON + r"""
const fills=await fill();
const original=await state();
const refs=A.refs;
const sources=[],targets=[];
for(const ref of refs){
  const s=one(original.sch.components,ref);
  const b=one(original.pcb.components,ref);
  if(s.pins.length!==2||b.padCount!==2||!s.value||s.footprint!==b.footprint)throw Error("fixture mismatch");
  const identical=original.sch.components.filter(x=>x.componentName===s.componentName &&
    x.footprint===s.footprint && x.value===s.value && !refs.includes(x.designator));
  if(!identical.length)throw Error("no template");
  sources.push(s.primitiveId);
  targets.push(b.primitiveId);
}
const owned=(await eda.pcb_PrimitiveComponent.getAll()).filter(x=>targets.includes(x.primitiveId));
if(owned.length!==refs.length||owned.some(x=>x.primitiveLock))throw Error("locked");
await guard();
for(const t of targets){
  if(!await eda.pcb_PrimitiveComponent.delete(t))throw Error("PCB omit");
}
await persist();
for(const t of sources){
  await guard();
  must(await eda.sch_SourcePrimitiveComponent.remove({...id,primitiveId:t,withWires:false}),"schematic omit");
}
await sync();
current=null;
const cutFills=await fill();
const missing=await state();
return {original,missing,fills,cutFills};
"""


def start(name, refs):
    need(len(refs)==len(set(refs)) and 1<=len(refs)<=3 and
         all(re.fullmatch("[RC][1-9][0-9]?",r) for r in refs), "invalid local case")
    job = directory(name)
    job.mkdir(parents=True)
    cli = native.LcedaCli(tmp=job/"cli")
    data, archive = native.source(cli,INDEX)
    path = clone(job, data)
    print(name, "inject",len(refs),flush=True)
    with editor(cli,path) as call:
        result = call("remove_both",INJECT,refs=refs)
    save(job/"injection.json",result)
    damaged = checked(path)
    print(name,"confirm",flush=True)
    # Reopen a byte-identical copy so even the editor's internal maintenance cannot
    # modify the frozen input used by subsequent independent repair attempts.
    confirm = clone(job,read_copy(job,damaged))
    with editor(cli,confirm) as call:
        missing = call("confirm_both",COMMON+"return await state();")
    save(job/"confirmed.json",missing)
    need(archive == native.source(cli, INDEX)[1] and checked(path)==damaged, "source changed")
    save(job/"fixture.json",dict(input=damaged,archive=archive,sessionClosed=True,
                                 original=sha(data),refs=refs,confirmed=checked(confirm)))
    print(name,"confirmed",missing["pcb"]["counts"]["components"],
          missing["drc"]["detailed"]["totalCount"],missing["erc"]["totalCount"],flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("name")
    p.add_argument("refs",nargs="+")
    args=p.parse_args()
    start(args.name,args.refs)
