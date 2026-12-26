"""Opt-in 555 continuity regression. Requires a released part ID; independent of blind trials."""
import argparse
from pathlib import Path
import sys
import json

AGENT = Path(__file__).resolve().parents[2]
for directory in ("power09", "recover09", "intent09"):
    sys.path.insert(0, str(AGENT/directory))
from native_power import (Copy, LcedaCli, clone, tree, normalized, need, plan_four, ends, read)
from native_copy import js_ops
from native_site import find_site

NEW = "R90001"
PART = "0603WAF2203T5E"
SKU = "C22961"


def check_quiet(cli):
    sessions = cli.run(["session", "list"])
    need(sessions["ok"] and all(s["status"] == "closed" for s in sessions["value"]), "editor busy")


def request(tk, out, label, body, **kw):
    # bind() verifies session, path and copy name. Also check live project at each write.
    tk._assert_write_allowed(label)
    functions = "".join("const "+key+" = async()=>{"+src+"\n};\n" for key,src in
                        [("sch",js_ops.SCH_READ),("board",js_ops.PCB_READ),
                         ("drc",js_ops.DRC),("erc",js_ops.ERC)])
    code = js_ops.op(functions + r"""
    const guard = async()=>{
      const info = await eda.dmt_Project.getCurrentProjectInfo();
      if(info.uuid!==A.projectId || info.name.replace(/^\//,'')!==A.copyName ||
         !/^SpecGuard-Copy-[a-f0-9]{10}$/.test(A.copyName)) throw Error("wrong copy");
    };
    const sync = async()=>{
      const reply = await barriers(A.projectId);
      if(!Object.values(reply).every(x=>x.ok)) throw Error("barrier");
    };
    const save = async()=>{
      if(!await eda.pcb_Document.save()) throw Error("persistence");
      await sync();
    };
    const state = async()=>{
      await guard();
      const schematic=await sch(), pcb=await board();
      const all=await eda.pcb_PrimitiveComponent.getAll();
      const values=Object.fromEntries(all.map(c=>[c.designator,(c.otherProperty||{}).Value||null]));
      const stack=(await eda.pcb_Layer.getAllLayers()).filter(l=>l.type==='SIGNAL'&&l.layerStatus===1)
                  .map(l=>l.id).sort((a,b)=>a-b);
      return {sch:schematic,pcb,values,stack,erc:await erc(),drc:await drc()};
    };
    await guard();
    """ + body)
    args = dict(**tk._identity(),pageUuid=tk.page_uuid,pcbUuid=tk.pcb_uuid,
                copyName=tk.doc.stem,ref=NEW,part=PART,sku=SKU,**kw)
    reply = tk.cli.invoke(tk.session,label,code,args,timeout_ms=180000)
    (out/(label+".json")).write_text(json.dumps(reply,ensure_ascii=False),encoding="utf8")
    print(label,flush=True)
    return reply


OMIT = """
const original=await state();
const source=original.sch.components.filter(c=>c.designator==='R8');
const pcb=original.pcb.components.filter(c=>c.designator==='R8');
if(source.length!==1||source[0].componentName!==A.part||source[0].footprint!=='R0603'||
   pcb.length!==1||original.pcb.counts.components!==31||original.pcb.counts.lines!==307||
   original.stack.join(',')!=='1,2'||!original.drc.gatePassed||
   original.sch.components.some(c=>c.designator===A.ref)) throw Error('fixture');
await openDoc(A.pcbUuid);
await guard();
const target=(await eda.pcb_PrimitiveComponent.getAll()).find(x=>x.primitiveId===pcb[0].primitiveId);
if(!target||target.primitiveLock||!await eda.pcb_PrimitiveComponent.delete(target.primitiveId))
  throw Error("omit");
await save();
await guard();
must(await eda.sch_SourcePrimitiveComponent.remove({projectId:A.projectId,
     schematicName:A.schematicName,pageName:A.pageName,primitiveId:source[0].primitiveId,
     withWires:false}),'erase');
await sync();
return {original,missing:await state()};
"""


BUILD = """
const devices=(await eda.lib_Device.search(A.part,undefined,undefined,undefined,10,1))
  .filter(x=>x.name===A.part&&x.footprint?.name==='R0603'&&x.supplierId===A.sku);
if(devices.length!==1)throw Error("ambiguous part");
await guard();
must(await eda.sch_SourcePrimitiveComponent.add({projectId:A.projectId,schematicName:A.schematicName,
  pageName:A.pageName,name:A.part,libraryUuid:devices[0].libraryUuid,designator:A.ref,
  x:A.sx,y:A.sy,rotation:0,mirror:false}),'new part');
await sync();
const schematic=await sch();
const rebuilt=schematic.components.filter(x=>x.designator===A.ref);
if(rebuilt.length!==1||rebuilt[0].componentName!==A.part)throw Error("part");
await openDoc(A.pcbUuid);
await guard();
if(!await eda.pcb_Document.importChanges(undefined,true))throw Error('import');
const items=(await eda.pcb_PrimitiveComponent.getAll()).filter(c=>c.designator===A.ref);
if(items.length!==1)throw Error("new component");
await guard();
if(!await eda.pcb_PrimitiveComponent.modify(items[0].primitiveId,{x:A.px,y:A.py,rotation:0,layer:1}))
   throw Error("placement");
if(!await eda.pcb_Layer.setTheNumberOfCopperLayers(4))throw Error("layers");
await save();
const placed=await state();
if(!placed.drc.gatePassed)throw Error("placement DRC");
const lines=(await eda.pcb_PrimitiveLine.getAll('CONT2')).filter(l=>l.primitiveId===A.cut);
if(lines.length!==1||lines[0].getState_PrimitiveLock())throw Error("scope");
await guard();
if(!await eda.pcb_PrimitiveLine.delete(A.cut))throw Error('break');
await save();
return {placed,gap:await board(),drc:await drc()};
"""


ROUTE = """
await openDoc(A.pcbUuid);
const plan=A.plan;
const segmentIds=async()=> (await eda.pcb_PrimitiveLine.getAll(plan.net)).map(t=>t.primitiveId);
const remove=async(ids)=>{
  await guard();
  if(ids.lines.length&&!await eda.pcb_PrimitiveLine.delete(ids.lines))throw Error('line undo');
  if(ids.vias.length&&!await eda.pcb_PrimitiveVia.delete(ids.vias))throw Error('via undo');
  await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
  await save();
};
const add=async()=>{
  const ids={lines:[],vias:[]};
  const before=await segmentIds();
  if(before.length!==A.keep.length||before.some(x=>!A.keep.includes(x)))throw Error("net drift");
  await guard();
  try{
    for(const [x,y] of plan.vias){
      const via=await eda.pcb_PrimitiveVia.create(plan.net,x,y,plan.hole,plan.diameter);
      if(!via?.primitiveId)throw Error("via");
      ids.vias.push(via.primitiveId);
    }
    for(const [z,a,b] of plan.tracks){
      const l=await eda.pcb_PrimitiveLine.create(plan.net,z,...a,...b,plan.width);
      if(!l?.primitiveId)throw Error("line");
      ids.lines.push(l.primitiveId);
    }
    await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
    await save();
    if(!(await drc()).gatePassed)throw Error("DRC");
    return ids;
  }catch(e){await remove(ids);throw e;}
};
const first=await add();
await remove(first);
const undone=await board(), reject=await drc();
if(reject.detailed.totalCount!==2)throw Error("rollback");
await add();
return {undone,reject,final:await state()};
"""


def run(src, out):
    need(src.stem.startswith("SpecGuard-Copy-") and src.is_file(), "isolated 555 source required")
    need(not out.exists() and src.parent not in out.parents, "fresh directory required")
    cli=LcedaCli(tmp=out/"calls")
    check_quiet(cli)
    doc=clone(src,out/"job")
    for stage in ("repair","reopen"):
        session=cli.open(doc)
        try:
            tk=Copy(session,cli)
            tk.bind(doc)
            if stage=="repair":
                result=request(tk,out,"inject",OMIT)
                missing=result["missing"]
                need(all("R8" not in [c["designator"] for c in missing[k]["components"]]
                         for k in ("sch","pcb")), "omission")
                site,=find_site(missing["sch"],missing["pcb"])["candidates"]
                need(site["footprint"]=="R0603","wrong footprint")
                sx,sy=site["schematic"]
                px,py=site["pcb"]
                segments=[l for l in missing["pcb"]["lines"] if l["net"]=="CONT2" and
                          l["layer"]==1 and 300<abs(l["startX"]-l["endX"])<400]
                cut,=segments
                repair=request(tk,out,"build",BUILD,sx=sx,sy=sy,px=px,py=py,cut=cut["primitiveId"])
                plan=plan_four(repair["gap"],repair["drc"])
                need(plan["net"]=="CONT2","wrong channel")
                keep=[l["primitiveId"] for l in repair["gap"]["lines"] if l["net"]==plan["net"]]
                request(tk,out,"route",ROUTE,plan=plan,keep=keep)
            else:
                request(tk,out,"again","return await state();")
        finally:
            cli.close(session)
            need(tree(src.parent)==read(out,"job/original"),"source drift")
    check_quiet(cli)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("source",type=Path)
    parser.add_argument("directory",type=Path)
    args=parser.parse_args()
    run(args.source.resolve(strict=True),args.directory.resolve())
