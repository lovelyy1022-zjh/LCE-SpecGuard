"""Read actual filled regions from a disposable copy of the official introductory example."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import uuid
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"net09"/"native"))
from live_matrix import LcedaCli, js_ops, sessions, need


def program():
    methods={"boot":js_ops.BOOT,"pcb":js_ops.PCB_READ,"sch":js_ops.SCH_READ,
             "drc":js_ops.DRC,"erc":js_ops.ERC}
    actions="".join(f"const {key}=async()=>{{\n{body}\n}};\n" for key,body in methods.items())
    return js_ops.op(actions+r"""
const env=await boot();
if(env.pcbs.length!==1 || env.schematics.length!==1 || env.schematics[0].pages.length!==1)
   throw Error("wrong document count");
const page=env.schematics[0].pages[0];
Object.assign(A,{projectId:env.project.uuid,pageUuid:page.uuid,pcbUuid:env.pcbs[0].uuid,
                 pageName:page.name,schematicName:env.schematics[0].name});
const guard=async()=>{
  const info=await eda.dmt_Project.getCurrentProjectInfo();
  if(info.uuid!==A.projectId || info.name.replace(/^\//,'')!==A.copyName ||
     !/^SpecGuard-Copy-[a-f0-9]{10}$/.test(A.copyName))throw Error("copy drift");
};
const collect=async(rebuild)=>{
  await openDoc(A.pcbUuid);
  await guard();
  const source=await eda.pcb_PrimitivePour.getAll();
  const poured=rebuild?await eda.pcb_PrimitivePour.rebuildAllCopperRegions():
                       await eda.pcb_PrimitivePoured.getAll();
  if(rebuild){
    if(!await eda.pcb_Document.save())throw Error("save");
    const checks=await barriers(A.projectId);
    if(!Object.values(checks).every(x=>x.ok))throw Error("barrier");
  }
  const copper=[];
  for(const obj of poured){
    const owner=obj.getState_PourPrimitiveId();
    const p=source.find(o=>o.getState_PrimitiveId()===owner);
    const data={layer:obj.getState_Layer(),owner,net:p?.getState_Net(),pieces:[]};
    for(const f of obj.getState_PourFills()){
      const piece={fill:f.fill,width:f.lineWidth};
      // The stock discretizer is unavailable on this client. Keep the exact arc commands.
      piece.paths=f.path.getSourceStrictComplex();
      data.pieces.push(piece);
    }
    copper.push(data);
  }
  const pads=(await eda.pcb_PrimitivePad.getAll()).map(p=>({
    id:p.getState_PrimitiveId(),n:p.getState_Net(),x:p.getState_X(),y:p.getState_Y(),
    z:p.getState_Layer(),rot:p.getState_Rotation(),shape:p.getState_Pad(),hole:p.getState_Hole()
  }));
  const rules=(await eda.pcb_PrimitiveRegion.getAll()).map(p=>p.getState_PrimitiveId());
  return {copper,pads,rules,board:await pcb(),drc:await drc()};
};
await guard();
const schematic=await sch(), checks=await erc();
if(!A.challenge){
  const saved=await collect(false);
  const regenerated=await collect(true);
  return {schematic,checks,saved,regenerated};
}
const original=await collect(true);
if(original.board.counts.components!==33 || original.pads.length!==83 || original.copper.length!==1)
  throw Error("wrong fixture");
const pad=original.pads.filter(p=>p.n==="GND"&&Math.abs(p.x-A.position[0])<.25&&Math.abs(p.y-A.position[1])<.25);
if(pad.length!==1)throw Error("pad missing");
const {x,y}=pad[0], r=75;
const path=eda.pcb_MathPolygon.createPolygon([x-r,y-r,"L",x+r,y-r,x+r,y+r,x-r,y+r,x-r,y-r]);
await guard();
const block=await eda.pcb_PrimitiveRegion.create(1,path,[7],"SpecGuard local no-pour",2,false);
const id=block?.getState_PrimitiveId();
if(!id)throw Error("no region");
let isolated;
try{
  isolated=await collect(true);
}finally{
  await guard();
  if(!await eda.pcb_PrimitiveRegion.delete(id))throw Error("undo");
}
const restored=await collect(true);
return {schematic,checks,target:pad[0].id,original,isolated,restored};
""")


def capture(archive,out,position=(2706.7,-1929.1)):
    need(not out.exists(),"new private directory required")
    cli=LcedaCli(tmp=out/"calls")
    sessions(cli)
    checksum=hashlib.sha256(archive.read_bytes()).hexdigest()
    with zipfile.ZipFile(archive) as bundle:
        entry,=[e for e in bundle.infolist() if e.filename.endswith("_快速入门.eprj2")]
        need(entry.file_size<50_000_000,"size")
        label="SpecGuard-Copy-"+uuid.uuid4().hex[:10]
        doc=out/label/(label+".eprj2")
        doc.parent.mkdir()
        doc.write_bytes(bundle.read(entry))
    for phase in ("challenge","reopen"):
        session=cli.open(doc,headless=True)
        try:
            need(session.headless and Path(session.project_path).resolve()==doc,"incorrect session")
            data=cli.invoke(session,"actual_fill",program(),
                            dict(copyName=label,challenge=phase=="challenge",position=position),timeout_ms=360000)
            (out/(phase+".json")).write_text(json.dumps(data,ensure_ascii=False),encoding="utf8")
            print(phase,flush=True)
        finally:
            cli.close(session)
    sessions(cli)
    need(checksum==hashlib.sha256(archive.read_bytes()).hexdigest(),"archive drift")
    (out/"verified.json").write_text(json.dumps(dict(archive=checksum,closed=True)))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("archive",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--second",action="store_true")
    a=parser.parse_args()
    capture(a.archive.resolve(strict=True),a.out.resolve(),(1830.7,-1968.5) if a.second else (2706.7,-1929.1))
