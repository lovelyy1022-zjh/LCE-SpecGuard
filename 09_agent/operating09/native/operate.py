"""Execute a current-only decision. Clean design, fault labels and historical BOM are not opened."""
import argparse
from isolated import (workspace, directory, native, load, save, read_copy, checked, sha, need)
from visible import project, decide
from dual_fixture import COMMON, editor, clone
from dual_apply import REBUILD
from dual_refresh import REFLOW


# Keep the previous local per-pad reconstruction API. Refresh only the new
# footprints and persist before repouring, avoiding a whole-project import.
MARKER = "result.fills=await fill();"
need(REBUILD.count(MARKER)==1,"unsupported local bridge")
LOCAL = REBUILD.replace(MARKER,r"""
  const api=eda.pcb_PrimitiveComponent;
  for(const p of A.plan){
    const t=one(await api.getAll(),p.ref);
    const [x,y,rotation]=p.pcb;
    if(Math.hypot(t.x-x,t.y-y)>.001||t.primitiveLock)throw Error("placement mismatch");
    await guard();
    if(!await api.modify(t.primitiveId,{x:x+1,y}))throw Error("placement refresh");
    if(!await api.modify(t.primitiveId,{x,y,rotation,layer:p.layer}))throw Error("placement restore");
  }
  await persist();
  result.initial=await fill();
  result.fills=await fill();
""")


def run(job,trial,partial=False,early=False):
    trial.mkdir()
    state=load(job/"confirmed.json")
    view=project(state)
    save(trial/"view.json",view)
    decision=decide(view)
    save(trial/"decision.json",decision)
    print("proposal",decision["status"],len(decision["actions"]),flush=True)
    if decision["status"]!="proposed":
        return False
    actions=decision["actions"]
    need(actions and (not partial or len(actions)>1),"empty scope")
    # Release the writable handle only after the decision is frozen. The
    # partial control intentionally drops the last action at the actuator.
    handle=load(job/"input.json")
    data=read_copy(job,handle)
    stage=clone(trial,data)
    cli=native.LcedaCli(tmp=trial/"cli")
    executable=actions[:-1] if partial else actions
    with editor(cli,stage) as call:
        result=call("native_local",LOCAL if early else REBUILD,plan=executable,whole=False)
    if not early and not partial and not result.get("failure"):
        # Opening the saved project anew avoids transient pin snapping during
        # the copper refresh. Do not disturb a trace to force a graphical update.
        save(trial/"created.json",result)
        mark=checked(stage)
        stage=clone(trial,read_copy(trial,mark))
        with editor(cli,stage) as call:
            refreshed=call("native_refresh",REFLOW,plan=executable)
        refreshed.update(created=result["created"],placed=result["placed"],prior=mark)
        result=refreshed
    save(trial/"edited.json",result)
    print("saved",len(result["placed"]),result["after"]["drc"]["detailed"]["totalCount"],flush=True)
    with editor(cli,stage) as call:
        reopened=call("native_reopen",COMMON+"return await state();")
    save(trial/"reopened.json",reopened)
    remaining=decide(project(reopened))
    save(trial/"followup.json",remaining)
    print("reopened",reopened["drc"]["detailed"]["totalCount"],
          "remaining",remaining["status"],len(remaining["actions"]),flush=True)
    need(data==read_copy(job,handle),"immutable fault drift")
    save(trial/"write.json",dict(file=checked(stage),partial=partial,early=early,
         inputHash=sha(data),sessionsClosed=True,submitted=len(executable)))
    return True


def safe_to_keep(job,trial):
    """Conservative post-write gate against the damaged input only."""
    from dual_grade import checks, protect
    from dual_plan import nodes, tagged, own
    before=load(job/"confirmed.json")
    proposal=load(trial/"decision.json")["actions"]
    selected={p["ref"] for p in proposal}
    try:
        for final in (load(trial/"edited.json")["after"],load(trial/"reopened.json")):
            protect(before,final,selected)
            need(all(x<=y for x,y in zip(checks(final),checks(before))),"native issue count")
            for p in proposal:
                ref=p["ref"]
                s=tagged(final["sch"]["components"],ref)
                b=tagged(final["pcb"]["components"],ref)
                meta=tagged(final["attrs"],ref)
                need(s["uniqueId"] and meta["uniqueId"]==s["uniqueId"],"device link")
                need(s["componentName"]==p["part"] and s["value"]==meta["value"]==p["value"] and
                     s["footprint"]==b["footprint"]==p["footprint"],"part")
                pads=own(final["pcb"],b)
                need(len(pads)==2 and nodes(final,ref)==p["nets"]==
                     {str(t["padNumber"]):t["net"] for t in pads},"terminal network")
    except (KeyError,TypeError,ValueError):
        return False
    return True


def rollback(job,trial):
    """Discard a rejected candidate and prove the original damaged state reopens."""
    from dual_grade import same_fault
    data=read_copy(job,load(job/"input.json"))
    original=clone(trial,data)
    proof=checked(original)
    need(proof["sha"]==sha(data),"recovery copy changed")
    cli=native.LcedaCli(tmp=trial/"cli")
    print("restore",flush=True)
    with editor(cli,original) as call:
        restored=call("native_recovery",COMMON+"return await state();")
    same_fault(load(job/"confirmed.json"),restored)
    need(decide(project(restored))==load(trial/"decision.json"),"recovery decision drift")
    save(trial/"recovery.json",dict(state=restored,file=checked(original),
                                     beforeOpen=proof["sha"],sessionsClosed=True))
    print("recovered",flush=True)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("job")
    p.add_argument("trial")
    p.add_argument("--partial",action="store_true")
    p.add_argument("--early",action="store_true",help="same-session refresh control")
    p.add_argument("--recover",action="store_true",help="reopen the unmodified input after rejection")
    args=p.parse_args()
    with workspace():
        job=directory(args.job)
        trial=native.isolate(job/directory(args.trial).name)
        if args.recover:
            need(not safe_to_keep(job,trial) and not (trial/"recovery.json").exists(),"not rejected")
            rollback(job,trial)
            return
        if not run(job,trial,args.partial,args.early):
            raise SystemExit(2)
        write=load(trial/"write.json")
        result=load(trial/"edited.json")
        follow=load(trial/"followup.json")
        if (write["partial"] or result.get("failure") or follow["status"]!="no_action"
                or not safe_to_keep(job,trial)
                or set(result["placed"])!={a["ref"] for a in load(trial/"decision.json")["actions"]}):
            rollback(job,trial)
        # Candidate promotion is deliberately separate from the hidden grader.


if __name__=="__main__":
    main()
