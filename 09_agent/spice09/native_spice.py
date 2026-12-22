"""Opt-in, isolated 555 copy only. Library replace and local single-layer routing."""
from pathlib import Path
import argparse
import sys
import math
from collections import Counter
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"root09"))
from native_copy import (clone,Copy,tree,diagnose,capture,normalized,record,js_ops,need,
                         parse,pack,LcedaCli,electrical)

GOOD="0603WAF2203T5E"
WRONG="0603WAF4702T5E"


def invoke(tk,name,body,**kw):
    tk.guard()
    tk._assert_write_allowed(name)
    code=js_ops.op("""
    const validate=async()=>{
      const p=await eda.dmt_Project.getCurrentProjectInfo();
      if(p.uuid!==A.projectId||p.name.replace(/^\\//,'')!==A.copyName)throw Error('copy drift');
    };
    await validate();
    """+body)
    return tk.cli.invoke(tk.session,name,code,dict(**tk._identity(),pageUuid=tk.page_uuid,
                         pcbUuid=tk.pcb_uuid,copyName=tk.doc.stem,**kw))


def change(tk,folder,old,new):
    need({old,new}=={GOOD,WRONG},"unsupported replacement")
    before=tk.sch_read()
    c,=[c for c in before["components"] if c["designator"]=="R8"]
    need(c["componentName"]==old and c["footprint"]=="R0603" and c["pinCount"]==2,"part drift")
    result=record(folder,"replace",invoke(tk,"swap_part","""
        const all=await eda.lib_Device.search(A.target,undefined,undefined,undefined,10,1);
        const candidates=all.filter(d=>d.name===A.target&&d.footprint?.name==='R0603'&&d.supplierId===A.sku);
        if(candidates.length!==1)throw Error('uncertain library device');
        const dev=candidates[0];
        const id={projectId:A.projectId,schematicName:A.schematicName,pageName:A.pageName,primitiveId:A.id};
        const prior=must(await eda.sch_SourcePrimitiveComponent.get(id),'get');
        await validate();
        const swap=must(await eda.sch_SourcePrimitiveComponent.replace({...id,libraryUuid:dev.libraryUuid,name:dev.name}),'swap');
        const after=must(await eda.sch_SourcePrimitiveComponent.get({...id,primitiveId:swap.primitiveId}),'verify');
        return {prior,swap,after,barriers:await barriers(A.projectId)};
        """,target=new,id=c["primitiveId"],sku="C22961" if new==GOOD else "C25819"))
    need(all(v["ok"] for v in result["barriers"].values()),"source barrier")
    after=record(folder,"after",tk.sch_read())
    d,=[c for c in after["components"] if c["designator"]=="R8"]
    need(d["componentName"]==new and d["footprint"]=="R0603","library mismatch")
    need(before["netlist"]["nets"]==after["netlist"]["nets"],"wiring drift")
    return d["value"]


def sync(tk,folder):
    sync=record(folder,"sync",invoke(tk,"swap_sync","""
        await openDoc(A.pageUuid);
        const sch=await eda.sch_Document.save();
        await openDoc(A.pcbUuid);
        await validate();
        const imported=await eda.pcb_Document.importChanges(undefined,true);
        const pcb=await eda.pcb_Document.save();
        return {sch,imported,pcb,barriers:await barriers(A.projectId)};
    """))
    need(all(sync[k] for k in ("sch","imported","pcb")) and all(v["ok"] for v in sync["barriers"].values()),"PCB import")
    capture(tk,folder)


def select_part(snapshot):
    # Known regression operating window in seconds, no access to the original BOM.
    need(not diagnose(snapshot)["unknown"],"unknown code")
    tested={}
    from copy import deepcopy
    for device,value in [(GOOD,"220kΩ"),(WRONG,"47kΩ"),("0603WAF1003T5E","100kΩ")]:
        trial=deepcopy(snapshot)
        r,=[c for c in trial["components"] if c["designator"]=="R8"]
        r.update(value=value,componentName=device)
        tested[device]=electrical(trial)["idealPeriodSeconds"]
    selected,=[name for name,t in tested.items() if 3.3<=t<=4.2]
    need(not 3.3<=electrical(snapshot)["idealPeriodSeconds"]<=4.2,"no timing fault")
    return dict(selected=selected,periods=tested)


def ends(line):
    return tuple((line[tag+"X"],line[tag+"Y"]) for tag in ("start","end"))


def cut(tk,path):
    path.mkdir()
    pcb=tk.pcb_read()
    lines=[l for l in pcb["lines"] if l["net"]=="LED_K"]
    nodes=Counter(pt for l in lines for pt in ends(l))
    ids=[l["primitiveId"] for l in lines if all(nodes[p]==2 for p in ends(l))]
    need(len(lines)==4 and len(ids)==2,"different routing")
    result=record(path,"cut",invoke(tk,"test_open","""
        await openDoc(A.pcbUuid);
        const matches=(await eda.pcb_PrimitiveLine.getAll('LED_K')).filter(l=>A.ids.includes(l.primitiveId));
        if(matches.length!==2||matches.some(l=>l.getState_PrimitiveLock()))throw Error("lock or identity");
        await validate();
        const deleted=await eda.pcb_PrimitiveLine.delete(A.ids);
        return {deleted,saved:await eda.pcb_Document.save(),barriers:await barriers(A.projectId)};
        """,ids=ids))
    need(result["deleted"] and result["saved"],"cut failed")
    record(path,"pcb",tk.pcb_read())
    r=record(path,"drc",tk.drc_check())
    need(r["detailed"]["totalCount"]>0,"break not observable")


def distance(p,a,b):
    x,y=b[0]-a[0],b[1]-a[1]
    norm=x*x+y*y
    t=max(0,min(1,((p[0]-a[0])*x+(p[1]-a[1])*y)/norm)) if norm else 0
    return math.hypot(p[0]-a[0]-t*x,p[1]-a[1]-t*y)


def separation(a,b,c,d):
    def cross(a,b,p):
        return (b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])
    if cross(a,b,c)*cross(a,b,d)<0 and cross(c,d,a)*cross(c,d,b)<0:
        return 0
    return min(distance(a,c,d),distance(b,c,d),distance(c,a,b),distance(d,a,b))


def route(pcb,drc,shortest=False):
    issues=drc["detailed"]["violations"]
    need(len(issues)==2 and all(x["errorType"]=="No Connection" and x["obj1Type"]=="Track"
                                  for x in issues),"expected two unconnected tracks")
    stubs=[l for l in pcb["lines"] if l["primitiveId"] in {i["obj1"] for i in issues}]
    need(len(stubs)==2,"missing stubs")
    (net,layer,width),={(l["net"],l["layer"],l["lineWidth"]) for l in stubs}
    pads=[(p["x"],p["y"]) for p in pcb["pads"] if p["net"]==net and p["layer"]==layer]
    need(len(pads)==2 and len([l for l in pcb["lines"] if l["net"]==net])==2 and
         not any(v["net"]==net for v in pcb["vias"]),"complex net")
    free=[]
    for line in stubs:
        end,=[p for p in ends(line) if min(math.dist(p,q) for q in pads)>.15]
        free.append(end)
    a,b=sorted(free)
    dx,dy=b[0]-a[0],b[1]-a[1]
    need(0<abs(dy)<dx and dx<600 and layer==1,"outside local routing window")
    obstacles=[(*ends(l),l["lineWidth"]/2) for l in pcb["lines"] if l["layer"]==layer and l["net"]!=net]
    for p in pcb["pads"]+pcb["vias"]:
        if p["net"]!=net and p.get("layer",layer) in (layer,12):
            point=(p["x"],p["y"])
            obstacles.append((point,point,p.get("diameter",30)/2))
    choices=[]
    paths=[]
    for frac in (0,.25,.5,.75,1):
        x=a[0]+frac*(dx-abs(dy))
        paths.append([a,(x,a[1]),(x+abs(dy),b[1]),b])
    for offset in (5,8,10,12,15,20,25):
        if dx-abs(dy)>2*offset+50:
            y=b[1]+math.copysign(offset,dy)
            for mid in (.4,.55,.7):
                x=a[0]+abs(dy)+offset
                t=x+mid*(dx-abs(dy)-2*offset)
                paths.append([a,(x,y),(t,y),(t+offset,b[1]),b])
    for path in paths:
        lines=[(u,v) for u,v in zip(path,path[1:]) if math.dist(u,v)>.001]
        clearance=min(separation(u,v,c,d)-r-width/2 for u,v in lines for c,d,r in obstacles)
        # Snapshot lacks actual pad extents and copper fills. The radius estimate
        # ranks proposals only. The editor's full rule deck gates every candidate.
        if (not shortest and clearance>=4) or (shortest and len(lines)<=2 and clearance>0):
            choices.append((len(lines),-clearance,lines))
    need(choices,"no clear candidate")
    _,gap,lines=min(choices)
    return dict(net=net,layer=layer,width=width,segments=lines,estimatedClearance=-gap,feasible=len(choices))


def connect(tk,path,shortest=False):
    path.mkdir()
    board=tk.pcb_read()
    plan=record(path,"plan",route(board,tk.drc_check(),shortest))
    need(plan["net"]=="LED_K" and board["counts"]["components"]==31,"regression scope")
    result=record(path,"write",invoke(tk,"local_route","""
        await openDoc(A.pcbUuid);
        await validate();
        const list=await eda.pcb_PrimitiveLine.getAll(A.net);
        if(list.length!==2||!list.every(l=>A.stubs.includes(l.primitiveId)))throw Error('stale geometry');
        const ids=[];
        try{
          for(const [a,b] of A.segments){
            const line=await eda.pcb_PrimitiveLine.create(A.net,A.layer,...a,...b,A.width);
            if(!line?.primitiveId)throw Error('route failed');
            ids.push(line.primitiveId);
          }
          return {ids,saved:await eda.pcb_Document.save(),barriers:await barriers(A.projectId)};
        }catch(e){
          if(ids.length)await eda.pcb_PrimitiveLine.delete(ids);
          throw e;
        }
    """,stubs=[l["primitiveId"] for l in board["lines"] if l["net"]==plan["net"]],**plan))
    need(result["saved"] and all(v["ok"] for v in result["barriers"].values()),"persist")
    capture(tk,path)
    if not parse((path/"drc.json").read_bytes())["gatePassed"]:
        rollback_route(tk,path,board)
        return None
    return plan


def rollback_route(tk,path,prior):
    ids=parse((path/"write.json").read_bytes())["ids"]
    now=tk.pcb_read()
    need(sorted(set(l["primitiveId"] for l in now["lines"])-set(l["primitiveId"] for l in prior["lines"]))==sorted(ids),
         "unexpected track changes")
    undo=record(path,"undo",invoke(tk,"undo_tracks","""
        await openDoc(A.pcbUuid);
        await validate();
        const current=await eda.pcb_PrimitiveLine.getAll('LED_K');
        if(current.filter(l=>A.ids.includes(l.primitiveId)).length!==A.ids.length)throw Error('scope');
        const deleted=await eda.pcb_PrimitiveLine.delete(A.ids);
        return {deleted,saved:await eda.pcb_Document.save(),barriers:await barriers(A.projectId)};
        """,ids=ids))
    need(undo["saved"] and undo["deleted"],"rollback")
    read=record(path,"restored",tk.pcb_read())
    for key in ("components","counts","pads","vias","lines","outline","netNames"):
        need(normalized(read[key])==normalized(prior[key]),"rollback drift "+key)


def validate(src,out):
    def get(key):
        return parse((out/(key+".json")).read_bytes())
    check_base=tree(src.parent)
    need(check_base==get("job/original"),"original changed")
    base=get("base/pcb")
    sch=get("base/sch")
    def cleaned(layout,kind):
        owned,=[x["primitiveId"] for x in layout["components"] if x["designator"]=="R8"]
        return normalized([{k:v for k,v in part.items() if k!="primitiveId" or not part[k].startswith(owned)}
                          for part in layout[kind]])
    for phase in ("wrong","fixed","short","again"):
        board=get(phase+"/pcb")
        current=get(phase+"/sch")
        for k in ("counts","vias","outline","netNames"):
            need(normalized(board[k])==normalized(base[k]),"board drift "+k)
        for k in ("components","pads"):
            need(cleaned(board,k)==cleaned(base,k),"placement or pad drift")
        for field in ("netFlags","netLabels","wires"):
            need(normalized(sch[field])==normalized(current[field]),"unselected wiring")
        need(current["netlist"]["nets"]==sch["netlist"]["nets"],"network mismatch")
        if phase=="wrong":
            for c in sch["components"]:
                if c["designator"]!="R8":
                    need(c in current["components"],"unselected part")
            need(get("wrong/values")==dict(get("base/values"),R8="47kΩ"),"PCB injection")
        else:
            need(normalized(sch["components"])==normalized(current["components"]) and
                 normalized(sch["netlist"])==normalized(current["netlist"]),"source not restored")
            need(get(phase+"/values")==get("base/values"),"PCB BOM")
        need(get(phase+"/drc")["gatePassed"] and get(phase+"/drc")["detailed"]["totalCount"]==0,"DRC")
    for key,target in [("wrong",WRONG),("fixed",GOOD)]:
        swap=get(key+"/replace")
        need(swap["after"]["properties"]["Manufacturer Part"]==target,"library part not replaced")
        need(get(key+"/sync")["imported"],"swap not imported")
        need(normalized(base["lines"])==normalized(get(key+"/pcb")["lines"]),"import changed traces")
    need(select_part(get("wrong/sch"))==get("fixed/choice"),"choice mismatch")
    broken=get("broken/pcb")
    paths=[name for name in ("routed","short") if (out/name/"plan.json").exists()]
    for stage in paths:
        need(pack(route(broken,get("broken/drc"),stage=="short"))==pack(get(stage+"/plan")),"routing mismatch")
        if (out/stage/"undo.json").exists():
            restored=get(stage+"/restored")
            for k in ("components","counts","pads","vias","lines","outline","netNames"):
                need(normalized(restored[k])==normalized(broken[k]),"rollback evidence")
    final=get("again/pcb")
    need(all(l in final["lines"] for l in broken["lines"]),"unselected track drift")
    def copper(board):
        return normalized([{k:v for k,v in l.items() if k!="primitiveId"} for l in board["lines"]])
    need(copper(final)==copper(base),"copper geometry mismatch")
    need(normalized(get("base/erc")["violations"])==normalized(get("again/erc")["violations"]),"ERC drift")
    need(get("base/drc")["detailed"]["totalCount"]==0,"initial DRC")
    return dict(counts=base["counts"],replaced=True,reopened=True,originalUnchanged=True,geometryRestored=True,
          selected=GOOD,changedNet=get(paths[-1]+"/plan")["net"],newSegments=len(get(paths[-1]+"/write")["ids"]),
          beforeDRC=0,openDRC=get("broken/drc")["detailed"]["totalCount"],
          routeDRC=[get(name+"/drc")["detailed"]["totalCount"] for name in paths],
          rollbacks=sum((out/name/"undo.json").exists() for name in paths),finalDRC=0,
          erc=get("again/erc")["byRule"],ercPassed=get("again/erc")["gatePassed"],releaseReady=False)


def run(src,out):
    src=src.resolve(strict=True)
    out=out.resolve()
    need(not out.exists() and src.parent not in out.parents,"fresh directory outside source required")
    cli=LcedaCli(tmp=out/"calls")
    status=cli.run(["session","list"])
    need(status["ok"] and all(s["status"]=="closed" for s in status["value"]),"not isolated")
    doc=clone(src,out/"job")
    s=cli.open(doc)
    try:
        tk=Copy(s,cli)
        tk.bind(doc)
        for name in ("base","wrong","fixed"):
            (out/name).mkdir()
        capture(tk,out/"base")
        baseline=parse((out/"base/pcb.json").read_bytes())
        need(baseline["counts"]["components"]==31 and baseline["counts"]["lines"]==307 and
             parse((out/"base/drc.json").read_bytes())["gatePassed"],"expected routed regression copy")
        need(change(tk,out/"wrong",GOOD,WRONG)=="47kΩ","wrong value")
        sync(tk,out/"wrong")
        choice=record(out/"fixed","choice",select_part(tk.sch_read()))
        need(change(tk,out/"fixed",WRONG,choice["selected"])=="220kΩ","not restored")
        sync(tk,out/"fixed")
        cut(tk,out/"broken")
        if not connect(tk,out/"routed"):
            need(connect(tk,out/"short",True),"no DRC-clean plan")
    finally:
        cli.close(s)
        need(tree(src.parent)==parse((out/"job/original.json").read_bytes()),"source drift")
    s=cli.open(doc)
    try:
        tk=Copy(s,cli)
        tk.bind(doc)
        (out/"again").mkdir()
        capture(tk,out/"again")
    finally:
        cli.close(s)
    return validate(src,out)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("source",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--check-only",action="store_true")
    a=parser.parse_args()
    print(pack((validate if a.check_only else run)(a.source,a.out)).decode())
