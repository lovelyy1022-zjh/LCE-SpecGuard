"""Secondary physical evidence from fresh copies of the native baseline and stored repair."""
import argparse
import json
from dual_fixture import directory, load, save, INDEX, native, read_copy, need, clone, editor
from dual_grade import canon

CAPTURE = r"""
A.pcbUuid=pcbs[0].uuid;
await onBoard();
const currentParts=await eda.pcb_PrimitiveComponent.getAll();
const target=currentParts.filter(p=>A.refs.includes(p.designator));
if(target.length!==A.refs.length)throw Error("missing footprint");
const copperSource=await eda.pcb_PrimitivePour.getAll();
const outline=p=>{
  const shape=p.getState_ComplexPolygon();
  if(Array.isArray(shape))return shape;
  if(typeof shape?.getSourceStrictComplex==="function")return shape.getSourceStrictComplex();
  return shape?.getSource?.()??shape;
};
const source=copperSource.map(p=>({
  id:p.getState_PrimitiveId(),net:p.getState_Net(),layer:p.getState_Layer(),
  width:p.getState_LineWidth(),priority:p.getState_PourPriority(),method:p.getState_PourFillMethod(),
  silos:p.getState_PreserveSilos(),outline:outline(p)
}));
const fill=A.baseline?await eda.pcb_PrimitivePour.rebuildAllCopperRegions():
                        await eda.pcb_PrimitivePoured.getAll();
if(A.baseline)await persist();
const copper=fill.map(p=>({
  layer:p.getState_Layer(),owner:p.getState_PourPrimitiveId(),pieces:p.getState_PourFills().map(
     f=>({fill:f.fill,width:f.lineWidth,paths:f.path.getSourceStrictComplex()}))
}));
const pads=await eda.pcb_PrimitivePad.getAll();
const properties=p=>({
  id:p.getState_PrimitiveId(),net:p.getState_Net(),layer:p.getState_Layer(),
  shape:p.getState_Pad(),hole:p.getState_Hole(),rotation:p.getState_Rotation(),
  number:p.getState_PadNumber(),x:p.getState_X(),y:p.getState_Y(),
  holeX:p.getState_HoleOffsetX(),holeY:p.getState_HoleOffsetY(),
  holeRotation:p.getState_HoleRotation(),plated:p.getState_Metallization(),
  type:p.getState_PadType(),special:p.getState_SpecialPad(),
  solder:p.getState_SolderMaskAndPasteMaskExpansion(),heat:p.getState_HeatWelding()
});
const pins=[];
for(const t of target){
  const owned=await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(t.primitiveId);
  for(const p of owned){
    const net=p.getState_Net();
    const byNet=await eda.pcb_PrimitivePad.getAll(undefined,net);
    const n=await eda.pcb_Net.getNet(net);
    pins.push({...properties(p),ref:t.designator,registered:n?.net===net,
      matched:byNet.some(r=>r.getState_PrimitiveId()===p.getState_PrimitiveId())});
  }
}
const layers=(await eda.pcb_Layer.getAllLayers()).filter(
 l=>l.type==="SIGNAL"&&l.layerStatus===1).map(l=>l.id).sort((a,b)=>a-b);
return {pins,layers,source,copper,pads:pads.map(properties),drc:await drc()};
"""


def measure(job, trial, name):
    out=native.isolate(trial/directory(name).name)
    out.mkdir()
    cli=native.LcedaCli(tmp=out/"cli")
    baseline,archive=native.source(cli,INDEX)
    receipt=load(trial/"receipt.json")
    original=load(job/"fixture.json")
    need(archive==original["archive"],"archive changed")
    current=read_copy(trial,receipt["file"])
    for label,data in (("baseline",baseline),("final",current)):
        path=clone(out,data)
        print(label,"capture",flush=True)
        with editor(cli,path) as call:
            obs=call("physical_"+label,CAPTURE,baseline=label=="baseline",refs=original["refs"])
        save(out/(label+".json"),obs)
    need(native.source(cli,INDEX)[1]==archive and read_copy(trial,receipt["file"])==current,"source drift")
    save(out/"receipt.json",dict(sessionsClosed=True,sourceUnchanged=True,
                                  target=receipt["file"]["sha"],archive=archive))
    return out


def verify(out):
    before,after=(load(out/(k+".json")) for k in ("baseline","final"))
    mark=load(out/"receipt.json")
    need(mark["sessionsClosed"] and mark["sourceUnchanged"],"incomplete sessions")
    need(mark["target"]==load(out.parent/"receipt.json")["file"]["sha"],"wrong trial")
    def normalize(state):
        rows=[{k:v for k,v in p.items() if k!="id"} for p in state["pins"]]
        unselected=[p for p in state["pads"] if p["id"] not in {t["id"] for t in state["pins"]}]
        return canon(rows),canon(unselected)
    a,u=normalize(before)
    b,v=normalize(after)
    need(a and len(a)==len(b),"missing physical data")
    return dict(targetPads=len(a),samePadProperties=a==b,otherPadsSame=u==v,
                registered=all(t["registered"] and t["matched"] for t in a+b),
                throughHole=all(t["plated"] and t["layer"]==12 for t in a+b),
                stackEqual=before["layers"]==after["layers"],signalLayers=after["layers"],
                samePourRules=canon(before["source"])==canon(after["source"]),
                sameFillCommands=canon(before["copper"])==canon(after["copper"]),
                drc=[s["drc"]["detailed"]["totalCount"] for s in (before,after)])


def compare_fill(out):
    """One filled layer on this exact fixture. Compare the stored CBB paths in mm²."""
    import sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"witness09"/"native"))
    from grade_fill import region
    from shapely import union_all
    from shapely.geometry import Point
    before,after=(load(out/(k+".json")) for k in ("baseline","final"))
    need(verify(out)["samePadProperties"],"different terminals")
    window=union_all([Point(p["x"],p["y"]).buffer(100,quad_segs=64) for p in before["pins"]])
    def footprint(snapshot, step):
        need(len(snapshot["copper"])==1 and snapshot["copper"][0]["layer"]==1,"unexpected fill")
        mesh=union_all([region(p,step) for p in snapshot["copper"][0]["pieces"]])
        need(mesh.is_valid and mesh.area>0,"invalid copper")
        return mesh
    result=[]
    for step in (1,.5,.25):
        a,b=footprint(before,step),footprint(after,step)
        delta=a.symmetric_difference(b)
        scale=.0254**2
        result.append(dict(stepDegrees=step,baseMm2=round(a.area*scale,6),
                           finalMm2=round(b.area*scale,6),differenceMm2=round(delta.area*scale,6),
                           percent=round(100*delta.area/a.area,7),
                           outside100MilMm2=round(delta.difference(window).area*scale,8)))
    return result


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("job")
    p.add_argument("trial")
    p.add_argument("name")
    p.add_argument("--offline",action="store_true")
    p.add_argument("--geometry",action="store_true",help="compare actual fill using Shapely 2")
    args=p.parse_args()
    job=directory(args.job)
    trial=native.isolate(job/directory(args.trial).name)
    out=native.isolate(trial/directory(args.name).name) if args.offline else measure(job,trial,args.name)
    result=verify(out)
    if args.geometry:
        result["fill"]=compare_fill(out)
    print(json.dumps(result))
