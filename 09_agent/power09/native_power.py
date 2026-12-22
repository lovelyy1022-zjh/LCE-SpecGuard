"""Opt-in native regression for a versioned 555 assembly in a new disposable clone."""
from pathlib import Path
import sys
import math
import json
from collections import Counter
from versions import bom,checked

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"intent09"))
from native_intent import (Copy,LcedaCli,record,need,pack,tree,capture,normalized,clone,save_check,
    read,invoke,omit,locate,rebuild,interrupt,ends,distance,separation,revert)

REV="3e0fa1426a3ba933a4698e4101d0f952dce4a39a"
BOM=dict(project="555",revision=REV,sha256="cd7af0700254d01ab50d73e840c2ce800799402ffcfc896fffb1d24dcb53b2cb")


def erase(tk,out):
    out.mkdir()
    sch=tk.sch_read()
    target,=[c for c in sch["components"] if c["designator"]=="R8"]
    need(target["footprint"]=="R0603" and all(c["designator"]!="R8" for c in tk.pcb_read()["components"]),
         "wrong copy")
    result=invoke(tk,"remove_source","""
        const id={projectId:A.projectId,schematicName:A.schematicName,pageName:A.pageName,primitiveId:A.id};
        await validate();
        must(await eda.sch_SourcePrimitiveComponent.remove({...id,withWires:false}),'remove');
        return {barriers:await barriers(A.projectId)};
    """,id=target["primitiveId"])
    record(out,"remove",result)
    need(all(v["ok"] for v in result["barriers"].values()),"not persistent")
    capture(tk,out)
    for kind in ("sch","pcb"):
        need("R8" not in {x["designator"] for x in read(out,kind)["components"]},"not omitted")


def choose(history,current,pcb,items):
    prior={c["designator"]:c for c in history["components"]}
    now={c["designator"]:c for c in current["components"]}
    have={c["designator"] for c in pcb["components"]}
    need(now.keys()==have and set(items)==set(prior) and have<prior.keys(),"history mismatch")
    ref,=prior.keys()-have
    c=prior[ref]
    row=items[ref]
    need(all(now[r]["componentName"]==prior[r]["componentName"] and
             now[r]["footprint"]==items[r]["package"] for r in have),"release mismatch")
    need(row["part"]==c["componentName"] and row["package"]==c["footprint"] and
         row["value"]==c["value"] and row["sku"],"BOM conflict")
    goal=locate(history,pcb)
    for pin in c["pins"]:
        net=goal["nets"][str(pin["pinNumber"])]
        need(any(w["net"]==net and [pin["x"],pin["y"]] in (w["line"][:2],w["line"][-2:])
                 for w in current["wires"]),"no matching wire")
    need(ref=="R8","outside fixture")
    return dict(ref=ref,part=row["part"],sku=row["sku"],pkg=row["package"],
        x=c["x"],y=c["y"],rotation=c["rotation"],mirror=c["mirror"])


def restore_source(tk,out,hist,items):
    out.mkdir()
    plan=record(out,"choice",choose(hist,tk.sch_read(),tk.pcb_read(),items))
    result=invoke(tk,"add_source","""
        const all=await eda.lib_Device.search(A.part,undefined,undefined,undefined,10,1);
        const devs=all.filter(d=>d.name===A.part&&d.footprint?.name===A.pkg&&d.supplierId===A.sku);
        if(devs.length!==1)throw Error('ambiguous catalog');
        await validate();
        const c=must(await eda.sch_SourcePrimitiveComponent.add({projectId:A.projectId,
           schematicName:A.schematicName,pageName:A.pageName,name:A.part,libraryUuid:devs[0].libraryUuid,
           designator:A.ref,x:A.x,y:A.y,rotation:A.rotation,mirror:A.mirror}),'add');
        return {id:c.primitiveId,barriers:await barriers(A.projectId)};
    """,**plan)
    record(out,"add",result)
    need(all(v["ok"] for v in result["barriers"].values()),"source not persistent")
    sch=record(out,"sch",tk.sch_read())
    c,=[c for c in sch["components"] if c["designator"]==plan["ref"]]
    need(c["componentName"]==plan["part"] and c["value"]==items[plan["ref"]]["value"],"incorrect part")
    need(normalized(sch["netlist"]["nets"])==normalized(hist["netlist"]["nets"]),"wiring conflict")


def layers(tk,out,set_four=False):
    result=invoke(tk,"inspect_stack","""
        await openDoc(A.pcbUuid);
        const active=async()=> (await eda.pcb_Layer.getAllLayers()).filter(
              l=>l.type==='SIGNAL'&&l.layerStatus===1).map(l=>l.id).sort((a,b)=>a-b);
        const before=await active();
        if(A.change){
           if(before.join(',')!=='1,2')throw Error('wrong stack');
           await validate();
           if(!await eda.pcb_Layer.setTheNumberOfCopperLayers(4))throw Error('layers');
           if(!await eda.pcb_Document.save())throw Error('save');
        }
        return {before,after:await active(),stack:await eda.pcb_Layer.getStackup(),
                barriers:await barriers(A.projectId)};
    """,change=set_four)
    record(out,"stack",result)
    need(result["after"]==[1,2,15,16] and all(v["ok"] for v in result["barriers"].values()),"stack mismatch")


def plan_four(board,drc):
    """Bounded four-layer channel. All via barrels checked against all layers."""
    errors=drc["detailed"]["violations"]
    need(len(errors)==2 and all(e["errorType"]=="No Connection" for e in errors),"expected single open")
    stubs=[l for l in board["lines"] if l["primitiveId"] in {e["obj1"] for e in errors}]
    need(len(stubs)==2,"unresolved end")
    (net,layer,width),={(l["net"],l["layer"],l["lineWidth"]) for l in stubs}
    need(layer==1 and width==10 and all(v["net"]!=net for v in board["vias"]),"channel scope")
    degree=Counter(p for l in board["lines"] if l["net"]==net for p in ends(l))
    contacts=[(p["x"],p["y"]) for p in board["pads"] if p["net"]==net]
    a,b=sorted(p for p,n in degree.items() if n==1 and all(math.dist(p,x)>1 for x in contacts))
    need(300<b[0]-a[0]<450 and abs(a[1]-b[1])<.001,"requires horizontal gap")
    obstacles=[(l["layer"],*ends(l),l["lineWidth"]/2) for l in board["lines"] if l["net"]!=net]
    for p in board["pads"]+board["vias"]:
        if p["net"]!=net:
            center=p["x"],p["y"]
            obstacles.append((p.get("layer",0),center,center,p.get("diameter",36)/2))
    mid=(a[0]+b[0])/2
    # Test fixture reserves the central top channel. Inside it, offset windows on
    # the two inner layers force a bottom crossing. Units are mil.
    windows={1:[(-88,88)],15:[(-18,115)],16:[(-115,18)],2:[(-150,-54),(54,150)]}
    choices=[]
    for dy in [0,-8,8,-12,12,-16,16,-20,20,-28,28]:
        y=a[1]+dy
        for outer in [100,110,120,130]:
            if mid-outer-a[0]<abs(dy)+20:
                continue
            for inner in [30,36,42]:
                vias=[(mid+x,y) for x in (-outer,-inner,inner,outer)]
                if min(math.dist(s,t) for s,t in zip(vias,vias[1:]))<36:
                    continue
                via_gap=min(distance(p,c,d)-rad-12 for p in vias for _,c,d,rad in obstacles)
                if via_gap<6:
                    continue
                for order in [(15,2,16),(16,2,15),(2,15,16),(15,16,2),(2,16,15),(16,15,2)]:
                    tracks=list(zip(order,vias,vias[1:]))
                    for pt,v,sign in [(a,vias[0],-1),(b,vias[-1],1)]:
                        elbow=(v[0]+sign*abs(dy),pt[1])
                        tracks.append((1,pt,elbow))
                        if dy:
                            tracks.append((1,elbow,v))
                    if any(max(s[0],t[0])+width/2>mid+left and min(s[0],t[0])-width/2<mid+right
                           for layer,s,t in tracks for left,right in windows[layer]):
                        continue
                    margin=min(via_gap,min(separation(s,t,c,d)-rad-width/2
                        for layer,s,t in tracks for z,c,d,rad in obstacles if z not in (1,2,15,16) or z==layer))
                    if margin>=6:
                        choices.append(((-round(margin,3),sum(math.dist(s,t) for _,s,t in tracks)),vias,tracks))
    need(choices,"no feasible route")
    rank,vias,tracks=min(choices)
    return dict(net=net,width=width,hole=12,diameter=24,vias=vias,tracks=tracks,
                feasible=len(choices),estimatedClearance=-rank[0])


def route_four(tk,out):
    out.mkdir()
    board=tk.pcb_read()
    plan=record(out,"plan",plan_four(board,tk.drc_check()))
    need(plan["net"]=="CONT2","outside regression")
    result=save_check(out,"route",invoke(tk,"add_layers","""
        await openDoc(A.pcbUuid);
        const now=await eda.pcb_PrimitiveLine.getAll(A.net);
        if(now.length!==A.expected.length||now.some(t=>!A.expected.includes(t.primitiveId)))throw Error('drift');
        await validate();
        const viaIds=[],lines=[];
        try{
          for(const [x,y] of A.vias){
            const via=await eda.pcb_PrimitiveVia.create(A.net,x,y,A.hole,A.diameter);
            if(!via?.primitiveId)throw Error("via");
            viaIds.push(via.primitiveId);
          }
          for(const [layer,s,t] of A.tracks){
            const line=await eda.pcb_PrimitiveLine.create(A.net,layer,...s,...t,A.width);
            if(!line?.primitiveId)throw Error("trace");
            lines.push(line.primitiveId);
          }
          const regions=await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
          return {viaIds,lines,regions:regions.length,saved:await eda.pcb_Document.save(),barriers:await barriers(A.projectId)};
        }catch(e){
          if(lines.length)await eda.pcb_PrimitiveLine.delete(lines);
          if(viaIds.length)await eda.pcb_PrimitiveVia.delete(viaIds);
          await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
          await eda.pcb_Document.save();
          throw e;
        }
    """,expected=[l["primitiveId"] for l in board["lines"] if l["net"]==plan["net"]],**plan))
    capture(tk,out)
    if not read(out,"drc")["gatePassed"]:
        revert(tk,out,board,result)
        raise ValueError("DRC failed, additions undone")


def validate(src,out,hist,items):
    def get(k):
        return read(out,k)
    need(tree(src.parent)==get("job/original"),"original changed")
    base=get("base/pcb")
    sch=get("base/sch")
    omitted=get("omitted/pcb")
    rebuilt=get("rebuilt/pcb")
    gap=get("gap/pcb")
    placement=locate(get("omitted/sch"),omitted)
    need(placement==get("rebuilt/placement"),"placement mismatch")
    need(get("source/choice")==choose(hist,get("missing/sch"),get("missing/pcb"),items),"choice drift")
    need("R8" not in get("missing/values") and not any(c["designator"]=="R8"
         for c in get("missing/sch")["components"]),"loss not observed")
    for k in ("components","lines","pads","vias","outline","netNames"):
        need(normalized(get("missing/pcb")[k])==normalized(omitted[k]),"removal drift")
        need(normalized(get("first/undone")[k])==normalized(gap[k]),"rollback drift")
    need(get("reject")["detailed"]["totalCount"]==2 and get("first/drc")["gatePassed"],"rollback DRC")
    need(normalized([c for c in sch["components"] if c["designator"]!="R8"])==
         normalized(get("missing/sch")["components"]),"unselected schematic components")
    def semantic(data):
        from copy import deepcopy
        parts=deepcopy(data["components"])
        for c in parts:
            if c["designator"]=="R8":
                for k in ("primitiveId","uniqueId"):
                    c.pop(k)
                for pin in c["pins"]:
                    pin.pop("pinId")
        return normalized(parts)
    def clean(board,k):
        owned,=[c["primitiveId"] for c in board["components"] if c["designator"]=="R8"]
        return normalized([{z:v for z,v in r.items() if z!="primitiveId" or not v.startswith(owned)}
                           for r in board[k]])
    for k in ("pads","components"):
        own,=[c["primitiveId"] for c in base["components"] if c["designator"]=="R8"]
        keep=[r for r in base[k] if not r["primitiveId"].startswith(own)]
        need(normalized(keep)==normalized(omitted[k]),"unselected omission drift")
    for stage in ["omitted","rebuilt","gap","first","routed","again"]:
        pcb=get(stage+"/pcb")
        for k in ("outline","netNames"):
            need(normalized(base[k])==normalized(pcb[k]),"boundary drift")
        if stage!="omitted":
            for k in ("pads","components"):
                need(clean(base,k)==clean(pcb,k),"placement drift")
        if stage not in ("gap","first","routed","again"):
            need(normalized(pcb["lines"])==normalized(base["lines"]),"unselected lines")
        if stage not in ("first","routed","again"):
            need(normalized(pcb["vias"])==normalized(base["vias"]),"unselected vias")
        if stage=="gap":
            continue
        current=get(stage+"/sch")
        for k in ("netFlags","netLabels","wires"):
            need(normalized(sch[k])==normalized(current[k]),"unselected schematic wiring")
        need(normalized(current["netlist"]["nets"])==normalized(sch["netlist"]["nets"]),"netlist changed")
        need(semantic(current)==semantic(sch),"unexpected identity or pin drift")
        if stage!="omitted":
            need(get(stage+"/values")==get("base/values"),"PCB BOM")
    removed,=[l for l in rebuilt["lines"] if l not in gap["lines"]]
    need(removed["net"]=="CONT2" and len(gap["lines"])+1==len(rebuilt["lines"]),"incorrect break")
    plan=plan_four(gap,get("gap/drc"))
    need(pack(plan)==pack(get("routed/plan")),"plan drift")
    def point(p):
        return tuple(round(x,3) for x in p)
    track=lambda z,a,b:(z,*sorted((point(a),point(b))))
    for stage in ("first","routed","again"):
        current=get(stage+"/pcb")
        new={}
        for k in ("lines","vias"):
            need(all(x in current[k] for x in gap[k]),"unselected copper")
            new[k]=[x for x in current[k] if x not in gap[k]]
            need(all(x["net"]==plan["net"] for x in new[k]),"wrong net")
        need(all(v["diameter"]==plan["diameter"] and v["holeDiameter"]==plan["hole"] for v in new["vias"])
             and sorted(point((v["x"],v["y"])) for v in new["vias"])==sorted(map(point,plan["vias"])),"via drift")
        need(all(l["lineWidth"]==plan["width"] for l in new["lines"]) and
             sorted(track(l["layer"],*ends(l)) for l in new["lines"])==
             sorted(track(*l) for l in plan["tracks"]),"route geometry drift")
        need(normalized(get(stage+"/erc")["violations"])==normalized(get("base/erc")["violations"]),"ERC drift")
    drc=[get(k+"/drc")["detailed"]["totalCount"] for k in ("base","omitted","rebuilt","gap","routed","again")]
    need(drc==[0,1,0,2,0,0],"DRC regression")
    stack=get("again/stack")
    copper=[x["layerId"] for x in stack["stack"]["layers"] if x["kind"]=="copper"]
    need(copper==[1,15,16,2] and stack["after"]==[1,2,15,16],"not four active layers")
    return dict(copper=copper,rollback=True,bomRevision=REV,bomCount=len(items),placement=placement["ref"],footprint=placement["footprint"],reopened=True,
                originalUnchanged=True,unselectedUnchanged=True,drc=drc,erc=get("again/erc")["byRule"],
                missingDRC=get("missing/drc")["detailed"]["totalCount"],
                vias=len(plan["vias"]),tracks=len(plan["tracks"]),layers=sorted({t[0] for t in plan["tracks"]}),
                candidates=plan["feasible"],pours=get("routed/route")["regions"],releaseReady=False)


def run(src,out,hist,items):
    need(not out.exists() and src.parent not in out.parents,"fresh external directory required")
    cli=LcedaCli(tmp=out/"calls")
    need(all(s["status"]=="closed" for s in cli.list_sessions()),"active editor session")
    doc=clone(src,out/"job")
    s=cli.open(doc)
    try:
        tk=Copy(s,cli)
        tk.bind(doc)
        (out/"base").mkdir()
        capture(tk,out/"base")
        base=read(out,"base/sch")
        need(normalized(base["netlist"]["nets"])==normalized(hist["netlist"]["nets"]),"wrong history")
        omit(tk,out/"omitted")
        erase(tk,out/"missing")
        restore_source(tk,out/"source",hist,items)
        rebuild(tk,out/"rebuilt")
        layers(tk,out/"rebuilt",True)
        interrupt(tk,out/"gap")
        route_four(tk,out/"first")
        revert(tk,out/"first",read(out,"gap/pcb"),read(out,"first/route"))
        need(not record(out,"reject",tk.drc_check())["gatePassed"],"rollback failed")
        route_four(tk,out/"routed")
    finally:
        cli.close(s)
        need(tree(src.parent)==read(out,"job/original"),"original drift")
    s=cli.open(doc)
    try:
        tk=Copy(s,cli)
        tk.bind(doc)
        (out/"again").mkdir()
        capture(tk,out/"again")
        layers(tk,out/"again")
    finally:
        cli.close(s)
    return validate(src,out,hist,items)


if __name__=="__main__":
    import argparse
    args=argparse.ArgumentParser()
    args.add_argument("source",type=Path)
    args.add_argument("out",type=Path)
    args.add_argument("snapshot",type=Path)
    args.add_argument("revision")
    args.add_argument("snapshot_sha256")
    args.add_argument("--check-only",action="store_true")
    a=args.parse_args()
    hist=json.loads(checked(a.snapshot,dict(project="555",revision=a.revision,sha256=a.snapshot_sha256),
                            "555",a.revision))
    items=bom(HERE.parents[1]/"输出"/"BOM.xlsx",BOM,"555",REV)
    src=a.source.resolve(strict=True)
    print(pack((validate if a.check_only else run)(src,a.out.resolve(),hist,items)).decode())
