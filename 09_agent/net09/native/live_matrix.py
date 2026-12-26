"""Run on disposable copies of JLCEDA's built-in projects. Do not publish the CAD files."""
from pathlib import Path
import argparse
import hashlib
import json
import sys
import uuid
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"root09"))
from native_copy import LcedaCli, js_ops, need


def deck():
    operations={"boot":js_ops.BOOT, "sch":js_ops.SCH_READ, "pcb":js_ops.PCB_READ,
                "drc":js_ops.DRC, "erc":js_ops.ERC}
    methods="".join(f"const {name}=async()=>{{\n{body}\n}};\n" for name,body in operations.items())
    return js_ops.op(methods + r"""
const env=await boot();
if(env.pcbs.length!==1 || env.schematics.length!==1 || env.schematics[0].pages.length!==1)
  return {skip:"multiple documents"};
const page=env.schematics[0].pages[0];
Object.assign(A,{projectId:env.project.uuid,pageUuid:page.uuid,pcbUuid:env.pcbs[0].uuid,
                 pageName:page.name,schematicName:env.schematics[0].name});
const guard=async()=>{
  const info=await eda.dmt_Project.getCurrentProjectInfo();
  if(info.uuid!==A.projectId || info.name.replace(/^\//,'')!==A.copyName ||
     !/^SpecGuard-Copy-[a-f0-9]{10}$/.test(A.copyName))throw Error("copy drift");
};
const state=async()=>{
  await guard();
  const s=await sch(), b=await pcb();
  const regions=(await eda.pcb_PrimitivePour.getAll())||[];
  const pours=regions.map(p=>({net:p.net,layer:p.layer,primitiveId:p.primitiveId}));
  return {sch:s,pcb:b,pours,erc:await erc(),drc:await drc()};
};
const fill=async()=>{
  await openDoc(A.pcbUuid);
  await guard();
  const regions=(await eda.pcb_PrimitivePour.rebuildAllCopperRegions())||[];
  if(!await eda.pcb_Document.save())throw Error("save");
  const ready=await barriers(A.projectId);
  if(!Object.values(ready).every(x=>x.ok))throw Error("barrier");
  return regions.map(x=>({net:x.getState_Net?.()??x.net??null,layer:x.getState_Layer?.()??x.layer??null}));
};
const initial=await state();
if(!A.mutate || !initial.pcb.lines.length || !initial.pcb.components.length)return {initial,cases:[]};
const prefill=await fill();
const baseline=await state();
const length=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1]);
const ends=l=>[[l.startX,l.startY],[l.endX,l.endY]];
const near=(p,q)=>length(p,q)<.02;
const candidates=board=>{
  const free=[];
  const terminals=[...board.pads,...board.vias];
  for(const l of board.lines){
    const pair=ends(l);
    for(let j=0;j<2;j++){
      const p=pair[j], q=pair[1-j];
      if(terminals.some(t=>t.net===l.net&&length(p,[t.x,t.y])<1))continue;
      if(board.lines.some(t=>t.layer===l.layer&&t.net===l.net&&t!==l&&ends(t).some(a=>near(a,p))))continue;
      free.push({p,q,l});
    }
  }
  const hits=[];
  for(let i=0;i<free.length;i++){
    const {p:a,q:u,l}=free[i];
    for(const {p:b,q:v,l:r} of free.slice(i+1)){
      if(l===r || !l.net || l.layer!==r.layer || l.net!==r.net || l.lineWidth!==r.lineWidth)continue;
      if(length(a,b)<10 || Math.abs(length(u,v)-length(u,a)-length(a,b)-length(b,v))>.01)continue;
      hits.push({net:l.net,layer:l.layer,lineWidth:l.lineWidth,ends:[a,b]});
    }
  }
  return hits;
};
const add=async(l,a,b)=>{
  await guard();
  const x=await eda.pcb_PrimitiveLine.create(l.net,l.layer,...a,...b,l.lineWidth);
  if(!x?.primitiveId)throw Error("line");
  return x.primitiveId;
};
const done=[];
let prior=baseline.pcb;
if(prior.lines.length>1800)return {initial,prefill,baseline,cases:[],skip:"large board"};
await openDoc(A.pcbUuid);
const eligible=prior.lines.filter(l=>l.net && [1,2,15,16].includes(l.layer) && length(...ends(l))>=60 &&
    (Math.abs(l.startX-l.endX)<.0001||Math.abs(l.startY-l.endY)<.0001))
   .sort((a,b)=>length(...ends(b))-length(...ends(a)));
const blocked=candidates(prior).map(t=>t.net);
const pick=ground=>eligible.find(l=>!blocked.includes(l.net)&&(/^(GND|VSS)$/i.test(l.net))===ground);
const schedule=[];
for(const mode of ["single","pair","ground"]){
  const first=pick(mode==="ground");
  if(!first)continue;
  blocked.push(first.net);
  if(mode==="pair"){
    const second=pick(false);
    if(!second)continue;
    blocked.push(second.net);
    schedule.push({mode,targets:[first,second]});
  }else schedule.push({mode,targets:[first]});
}
for(const {mode,targets} of schedule){
  const ids=targets.map(l=>l.primitiveId);
  const current=(await eda.pcb_PrimitiveLine.getAll()).filter(l=>ids.includes(l.primitiveId));
  if(current.length!==ids.length || current.some(l=>l.getState_PrimitiveLock()))continue;
  await guard();
  if(!await eda.pcb_PrimitiveLine.delete(ids))throw Error("remove");
  const stops=[];
  for(const l of targets){
    const [a,b]=ends(l);
    const pos=f=>a.map((x,i)=>x+(b[i]-x)*f);
    stops.push([pos(.30),pos(.70)]);
    await add(l,a,pos(.30)); await add(l,pos(.70),b);
  }
  const empty=await fill(), broken=await pcb(), report=await drc();
  const beforeGaps=candidates(prior);
  const solutions=candidates(broken).filter(t=>!beforeGaps.some(
    old=>old.net===t.net&&old.layer===t.layer&&old.ends.every(p=>t.ends.some(q=>near(p,q)))));
  // Gold injection records are used solely to reject off-target writes.
  if(solutions.length!==stops.length || !targets.every((t,i)=>solutions.some(
       c=>t.net===c.net&&t.layer===c.layer&&t.lineWidth===c.lineWidth&&
       stops[i].every(p=>c.ends.some(q=>near(p,q)))))){
    done.push({mode,targets,empty,report,rejected:true});
    break;
  }
  for(const sol of solutions)await add(sol,...sol.ends);
  const filled=await fill();
  prior=await pcb();
  const post=await drc();
  done.push({mode,targets,empty,report,solutions,filled,post});
  if(post.detailed.totalCount!==baseline.drc.detailed.totalCount)break;
}
return {initial,prefill,baseline,cases:done,final:await state()};
""")


def sessions(cli):
    reply=cli.run(["session","list"])
    need(reply["ok"] and all(s["status"]=="closed" for s in reply["value"]),"editor busy")


def execute(cli,path,mutate):
    need(path.stem==path.parent.name and not path.is_symlink(),"wrong copy")
    session=cli.open(path,headless=True)
    try:
        need(session.headless and Path(session.project_path).resolve()==path,"wrong session")
        return cli.invoke(session,"live_matrix",deck(),dict(copyName=path.stem,mutate=mutate),
                          timeout_ms=360000)
    finally:
        cli.close(session)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def run(archive,out,indices):
    need(not out.exists(),"fresh report directory required")
    cli=LcedaCli(tmp=out/"cli")
    sessions(cli)
    first=digest(archive.read_bytes())
    with zipfile.ZipFile(archive) as bundle:
        for i in indices:
            entry=bundle.infolist()[i]
            need(entry.filename.endswith(".eprj2") and entry.file_size<50_000_000,"example type")
            label="SpecGuard-Copy-"+uuid.uuid4().hex[:10]
            job=out/f"board{i}"
            work=job/label
            work.mkdir(parents=True)
            path=work/(label+".eprj2")
            data=bundle.read(entry)
            path.write_bytes(data)
            (job/"source.json").write_text(json.dumps(dict(name=entry.filename,sha=digest(data))))
            try:
                for phase in ("run","again"):
                    print(i,phase,flush=True)
                    report=execute(cli,path,phase=="run")
                    (job/(phase+".json")).write_text(json.dumps(report,ensure_ascii=False),encoding="utf8")
                    if "initial" not in report:
                        print(i,report.get("skip"),flush=True)
                        break
                    print(i,report["initial"]["pcb"]["counts"],len(report["cases"]),flush=True)
            except Exception as error:
                print(i,type(error).__name__,str(error)[:250],flush=True)
                sessions(cli)
            need(first==digest(archive.read_bytes()),"source drift")
    sessions(cli)
    (out/"verified.json").write_text(json.dumps(dict(source=first,sessionsClosed=True)))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("archive",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("indices",nargs="+",type=int)
    a=p.parse_args()
    run(a.archive.resolve(strict=True),a.out.resolve(),a.indices)
