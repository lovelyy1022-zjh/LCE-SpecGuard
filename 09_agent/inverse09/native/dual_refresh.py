"""Retry an otherwise correct staged local repair after a full native copper reflow."""
import argparse
from dual_fixture import COMMON, INDEX, directory, native, read_copy, save, load, checked, clone, editor, need
from dual_plan import infer, own, tagged
from dual_grade import assess, drc, protect, terminals

REFLOW=COMMON+r"""
await onBoard();
const api=eda.pcb_PrimitiveComponent;
const all=await api.getAll();
for(const p of A.plan){
  const t=one(all,p.ref);
  const [x,y,angle]=p.pcb;
  if(Math.hypot(t.x-x,t.y-y)>.001||t.primitiveLock)throw Error("incorrect component");
  await guard();
  if(!await api.modify(t.primitiveId,{x:x+1,y}))throw Error("placement refresh");
  if(!await api.modify(t.primitiveId,{x,y,rotation:angle,layer:p.layer}))throw Error("placement restore");
}
await persist();
const initial=await fill();
const fills=await fill();
return {initial,fills,after:await state()};
"""


def reflow(job,prior,trial):
    source=load(job/"fixture.json")
    manifest=load(prior/"manifest.json")
    rows=infer(manifest,load(job/"confirmed.json"))
    need(not assess(job,prior)["accepted"],"existing stage already accepted")
    staged=load(prior/"reopened.json")
    base=load(job/"injection.json")["original"]
    protect(base,staged,set(source["refs"]))
    for r in rows:
        need(terminals(base,r["ref"])==terminals(staged,r["ref"]),"different part")
    extra=[v for v in drc(staged) if v not in drc(base)]
    selected={p["primitiveId"] for r in rows
              for p in own(staged["pcb"],tagged(staged["pcb"]["components"],r["ref"]))}
    need(extra and all(v["errorType"]=="Safe Spacing" and v["obj1Type"]=="Copper Region(Filled)"
                       and v["obj2Type"]=="TH Pad" and v["obj2"] in selected for v in extra),
         "unsupported residual")
    previous=load(prior/"receipt.json")
    data=read_copy(prior,previous["file"])
    trial.mkdir()
    save(trial/"plan.json",rows)
    save(trial/"manifest.json",manifest)
    path=clone(trial,data)
    cli=native.LcedaCli(tmp=trial/"cli")
    print("refresh",flush=True)
    with editor(cli,path) as call:
        reply=call("refresh",REFLOW,plan=rows)
    # Preserve the actual original creation record. This retry only touches placement and fill.
    previous_result=load(prior/"result.json")
    reply.update(created=previous_result["created"],placed=previous_result["placed"],parent=prior.name)
    save(trial/"result.json",reply)
    print("reopen",len(drc(reply["after"])),flush=True)
    with editor(cli,path) as call:
        again=call("verify_refresh",COMMON+"return await state();")
    save(trial/"reopened.json",again)
    need(read_copy(prior,previous["file"])==data and native.source(cli,INDEX)[1]==source["archive"],
         "source changed")
    read_copy(job,source["input"])
    save(trial/"receipt.json",dict(file=checked(path),parent=prior.name,initial=previous["file"]["sha"],
         sessionsClosed=True,inputUnchanged=True,archiveUnchanged=True))
    print(assess(job,trial),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("job")
    p.add_argument("prior")
    p.add_argument("name")
    args=p.parse_args()
    job=directory(args.job)
    reflow(job,native.isolate(job/directory(args.prior).name),native.isolate(job/directory(args.name).name))
