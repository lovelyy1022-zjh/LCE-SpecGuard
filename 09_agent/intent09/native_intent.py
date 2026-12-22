"""Opt-in 555 regression in a new library-external folder. Never operates on the original."""
import argparse
from pathlib import Path
import sys
import math
from collections import Counter
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"spice09"))
from native_spice import (invoke,ends,distance,separation,need,Copy,LcedaCli,tree,
                          record,pack,parse,capture,normalized,clone)


def read(folder,key):
    return parse((folder/(key+".json")).read_bytes())


def save_check(out,key,reply):
    record(out,key,reply)
    need(reply["saved"] and all(v["ok"] for v in reply["barriers"].values()),"persistence")
    return reply


def omit(tk,out):
    out.mkdir()
    board=tk.pcb_read()
    c,=[c for c in board["components"] if c["designator"]=="R8"]
    need(c["footprint"]=="R0603" and board["counts"]["components"]==31 and
         board["counts"]["lines"]==307 and tk.drc_check()["gatePassed"],"wrong baseline")
    save_check(out,"omission",invoke(tk,"remove_one","""
        await openDoc(A.pcbUuid);
        const targets=(await eda.pcb_PrimitiveComponent.getAll()).filter(c=>c.designator==='R8');
        if(targets.length!==1||targets[0].primitiveId!==A.id||targets[0].primitiveLock)throw Error("scope");
        await validate();
        if(!await eda.pcb_PrimitiveComponent.delete(A.id))throw Error('delete');
        return {saved:await eda.pcb_Document.save(),barriers:await barriers(A.projectId)};
    """,id=c["primitiveId"]))
    capture(tk,out)
    need(read(out,"pcb")["counts"]["components"]==30,"missing part not observed")


def locate(sch,board):
    have={c["designator"] for c in board["components"]}
    wanted={c["designator"]:c for c in sch["components"]}
    need(have<wanted.keys() and len(wanted)-len(have)==1,"not a single omitted part")
    ref,=wanted.keys()-have
    part=wanted[ref]
    need(part["footprint"]=="R0603" and part["pinCount"]==2,"unsupported geometry")
    nets={str(t["pinNumber"]):k for k,entries in sch["netlist"]["nets"].items()
          for t in entries if t["designator"]==ref}
    need(len(set(nets.values()))==2,"two distinct nets required")
    def anchors(net):
        occupied=[(p["x"],p["y"]) for p in board["pads"]+board["vias"] if p["net"]==net]
        return {p for l in board["lines"] if l["layer"]==1 and l["net"]==net
                for p in ends(l) if all(math.dist(p,v)>1 for v in occupied)}
    # 0603 center pitch in mil. Horizontal placement, pin 1 to the left.
    pairs=[(a,b) for a in anchors(nets["1"]) for b in anchors(nets["2"])
           if abs(a[1]-b[1])<.1 and abs((b[0]-a[0])-59.32)<.25]
    need(len(pairs)==1,"ambiguous placement")
    a,b=pairs[0]
    x,y=round((a[0]+b[0])/2,1),round((a[1]+b[1])/2,1)
    need(all(math.dist((x,y),(c["x"],c["y"]))>35 for c in board["components"]),"occupied site")
    return dict(ref=ref,nets=nets,x=x,y=y,footprint=part["footprint"],rotation=0,layer=1)


def rebuild(tk,out):
    out.mkdir()
    plan=record(out,"placement",locate(tk.sch_read(),tk.pcb_read()))
    need(plan["ref"]=="R8","wrong target for regression")
    save_check(out,"placementResult",invoke(tk,"reconstruct","""
        await openDoc(A.pcbUuid);
        const all=await eda.pcb_PrimitiveComponent.getAll();
        if(all.length!==30||all.some(c=>c.designator===A.ref))throw Error("stale board");
        await validate();
        if(!await eda.pcb_Document.importChanges(undefined,true))throw Error("import");
        const items=(await eda.pcb_PrimitiveComponent.getAll()).filter(c=>c.designator===A.ref);
        if(items.length!==1)throw Error("import did not add expected element");
        await validate();
        const target=items[0];
        const moved=await eda.pcb_PrimitiveComponent.modify(target.primitiveId,
            {x:A.x,y:A.y,rotation:A.rotation,layer:A.layer});
        if(!moved)throw Error('move');
        return {added:target.primitiveId,saved:await eda.pcb_Document.save(),barriers:await barriers(A.projectId)};
    """,**plan))
    capture(tk,out)
    restored=read(out,"pcb")
    c,=[c for c in restored["components"] if c["designator"]==plan["ref"]]
    need(all(c[k]==plan[k] for k in ("x","y","rotation","layer","footprint")) and
         {str(p["padNumber"]):p["net"] for p in c["pads"]}==plan["nets"],"wrong placement")
    need(read(out,"drc")["gatePassed"],"rebuild failed DRC")


def interrupt(tk,out):
    out.mkdir()
    candidates=[l for l in tk.pcb_read()["lines"] if l["net"]=="CONT2" and l["layer"]==1]
    target=max(candidates,key=lambda l:math.dist(*ends(l)))
    need(len(candidates)==4 and 300<math.dist(*ends(target))<400,"unsupported cut")
    save_check(out,"break",invoke(tk,"open_trace","""
        await openDoc(A.pcbUuid);
        const t=(await eda.pcb_PrimitiveLine.getAll('CONT2')).filter(l=>l.primitiveId===A.id);
        if(t.length!==1||t[0].getState_PrimitiveLock())throw Error('scope');
        await validate();
        if(!await eda.pcb_PrimitiveLine.delete(A.id))throw Error('no cut');
        return {saved:await eda.pcb_Document.save(),barriers:await barriers(A.projectId)};
    """,id=target["primitiveId"]))
    record(out,"pcb",tk.pcb_read())
    record(out,"drc",tk.drc_check())
    need(not read(out,"drc")["gatePassed"],"no connection error")


def plan_layers(board,drc):
    errors=drc["detailed"]["violations"]
    need(len(errors)==2 and all(e["errorType"]=="No Connection" and e["obj1Type"]=="Track"
                                 for e in errors),"expected isolated gap")
    stubs=[l for l in board["lines"] if l["primitiveId"] in {e["obj1"] for e in errors}]
    need(len(stubs)==2,"ambiguous stubs")
    (net,layer,width),={(l["net"],l["layer"],l["lineWidth"]) for l in stubs}
    need(layer==1 and width==10 and not any(v["net"]==net for v in board["vias"]),"unsupported net")
    contacts=[(p["x"],p["y"]) for p in board["pads"] if p["net"]==net]
    degree=Counter(p for l in board["lines"] if l["net"]==net for p in ends(l))
    a,b=sorted(p for p,d in degree.items() if d==1 and all(math.dist(p,q)>1 for q in contacts))
    need(abs(a[1]-b[1])<.001 and 260<b[0]-a[0]<500,"horizontal channel required")
    obstacles=[(l["layer"],*ends(l),l["lineWidth"]/2) for l in board["lines"] if l["net"]!=net]
    for p in board["pads"]+board["vias"]:
        if p["net"]!=net:
            center=p["x"],p["y"]
            obstacles.append((p.get("layer",0),center,center,p.get("diameter",36)/2))
    mid=(a[0]+b[0])/2
    # Experimental top-layer reservation between mid-50 and mid+50 mil.
    options=[]
    for offset in (0,-8,8,-12,12,-16,16,-20,20):
        for reach in (70,80,95,110):
            y=a[1]+offset
            v1,v2=(mid-reach,y),(mid+reach,y)
            if min(v1[0]-a[0],b[0]-v2[0])<abs(offset)+24:
                continue
            vias=[v1,v2]
            tracks=[(2,v1,v2)]
            for end,via,sign in [(a,v1,-1),(b,v2,1)]:
                elbow=(via[0]+sign*abs(offset),end[1])
                tracks.append((1,end,elbow))
                if offset:
                    tracks.append((1,elbow,via))
            margin=min([distance(p,c,d)-radius-12 for p in vias for _,c,d,radius in obstacles]+
                [separation(s,t,c,d)-radius-width/2 for side,s,t in tracks
                 for z,c,d,radius in obstacles if z not in (1,2) or z==side])
            if margin>=6:
                length=sum(math.dist(s,t) for _,s,t in tracks)
                options.append(([-round(margin,3),length,reach],vias,tracks))
    need(options,"no via pair with clearance")
    rank,vias,tracks=min(options)
    return dict(net=net,vias=vias,tracks=tracks,width=width,hole=12,diameter=24,feasible=len(options),
                estimatedClearance=-rank[0],topReservation=[mid-50,mid+50])


def reroute(tk,out):
    out.mkdir()
    board=tk.pcb_read()
    plan=record(out,"plan",plan_layers(board,tk.drc_check()))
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


def revert(tk,out,board,result):
    save_check(out,"rollback",invoke(tk,"remove_layers","""
        await openDoc(A.pcbUuid);
        await validate();
        if(!await eda.pcb_PrimitiveLine.delete(A.lines))throw Error('lines');
        if(!await eda.pcb_PrimitiveVia.delete(A.vias))throw Error('vias');
        await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
        return {saved:await eda.pcb_Document.save(),barriers:await barriers(A.projectId)};
    """,lines=result["lines"],vias=result["viaIds"]))
    after=record(out,"undone",tk.pcb_read())
    for key in ("components","lines","pads","vias","outline","netNames"):
        need(normalized(after[key])==normalized(board[key]),"rollback mismatch")


def joint_fault(tk,out):
    from native_spice import GOOD,WRONG,change,sync,select_part
    for name in ("wrong","fix"):
        (out/name).mkdir()
    need(change(tk,out/"wrong",GOOD,WRONG)=="47kΩ","failed injection")
    sync(tk,out/"wrong")
    need(read(out,"wrong/values")["R8"]=="47kΩ","PCB injection not observed")
    omit(tk,out/"omitted")
    # Neither file now has the correct part. Use only a timing constraint and surviving stubs.
    faulty=tk.sch_read()
    site=record(out,"missing",locate(faulty,tk.pcb_read()))
    choice=record(out,"choice",select_part(faulty))
    need(site["ref"]=="R8","outside timing benchmark")
    need(change(tk,out/"fix",WRONG,choice["selected"])=="220kΩ","unexpected choice")
    save_check(out,"sourceSave",invoke(tk,"save_source","""
        await openDoc(A.pageUuid);
        await validate();
        return {saved:await eda.sch_Document.save(),barriers:await barriers(A.projectId)};
    """))
    rebuild(tk,out/"rebuilt")


def run(src,out,joint=False):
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
        (out/"base").mkdir()
        capture(tk,out/"base")
        base=read(out,"base/pcb")
        need(base["counts"]["components"]==31 and base["counts"]["lines"]==307 and
             read(out,"base/drc")["gatePassed"],"expected 555 regression")
        if joint:
            joint_fault(tk,out)
        else:
            omit(tk,out/"omitted")
            rebuild(tk,out/"rebuilt")
        interrupt(tk,out/"gap")
        reroute(tk,out/"routed")
    finally:
        cli.close(s)
        need(tree(src.parent)==read(out,"job/original"),"source drift")
    s=cli.open(doc)
    try:
        tk=Copy(s,cli)
        tk.bind(doc)
        (out/"again").mkdir()
        capture(tk,out/"again")
    finally:
        cli.close(s)
    return validate(src,out)


def validate(src,out):
    from native_spice import select_part
    def get(k):
        return read(out,k)
    need(tree(src.parent)==get("job/original"),"original changed")
    joint=(out/"wrong").exists()
    base=get("base/pcb")
    sch=get("base/sch")
    omitted=get("omitted/pcb")
    rebuilt=get("rebuilt/pcb")
    gap=get("gap/pcb")
    placement=locate(get("omitted/sch"),omitted)
    need(placement==get("rebuilt/placement"),"placement mismatch")
    if joint:
        need(placement==get("missing") and select_part(get("omitted/sch"))==get("choice"),"timing selection")
        need(get("wrong/values")==dict(get("base/values"),R8="47kΩ"),"bad joint injection")
        need(get("wrong/drc")["gatePassed"],"unexpected pre-omission DRC")
        need("R8" not in get("omitted/values"),"not missing")
    def clean(board,k):
        owned,=[c["primitiveId"] for c in board["components"] if c["designator"]=="R8"]
        return normalized([{z:v for z,v in r.items() if z!="primitiveId" or not v.startswith(owned)}
                           for r in board[k]])
    for k in ("pads","components"):
        own,=[c["primitiveId"] for c in base["components"] if c["designator"]=="R8"]
        keep=[r for r in base[k] if not r["primitiveId"].startswith(own)]
        need(normalized(keep)==normalized(omitted[k]),"unselected omission drift")
    for stage in (["wrong"] if joint else [])+["omitted","rebuilt","gap","routed","again"]:
        pcb=get(stage+"/pcb")
        for k in ("outline","netNames"):
            need(normalized(base[k])==normalized(pcb[k]),"boundary drift")
        if stage!="omitted":
            for k in ("pads","components"):
                need(clean(base,k)==clean(pcb,k),"placement drift")
        if stage not in ("gap","routed","again"):
            need(normalized(pcb["lines"])==normalized(base["lines"]),"unselected lines")
        if stage not in ("routed","again"):
            need(normalized(pcb["vias"])==normalized(base["vias"]),"unselected vias")
        if stage=="gap":
            continue
        current=get(stage+"/sch")
        for k in ("netFlags","netLabels","wires"):
            need(normalized(sch[k])==normalized(current[k]),"unselected schematic wiring")
        need(current["netlist"]["nets"]==sch["netlist"]["nets"],"netlist changed")
        if stage in ("wrong","omitted") and joint:
            need(all(c in current["components"] for c in sch["components"] if c["designator"]!="R8"),
                 "unselected source drift")
        else:
            need(normalized(current["components"])==normalized(sch["components"]),"schematic drift")
            if stage!="omitted":
                need(get(stage+"/values")==get("base/values"),"PCB BOM")
    removed,=[l for l in rebuilt["lines"] if l not in gap["lines"]]
    need(removed["net"]=="CONT2" and len(gap["lines"])+1==len(rebuilt["lines"]),"incorrect break")
    plan=plan_layers(gap,get("gap/drc"))
    need(pack(plan)==pack(get("routed/plan")),"plan drift")
    def point(p):
        return tuple(round(x,3) for x in p)
    track=lambda z,a,b:(z,*sorted((point(a),point(b))))
    for stage in ("routed","again"):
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
    return dict(joint=joint,placement=placement["ref"],footprint=placement["footprint"],reopened=True,
                originalUnchanged=True,unselectedUnchanged=True,drc=drc,erc=get("again/erc")["byRule"],
                periods=get("choice")["periods"] if joint else None,
                vias=len(plan["vias"]),tracks=len(plan["tracks"]),layers=sorted({t[0] for t in plan["tracks"]}),
                candidates=plan["feasible"],pours=get("routed/route")["regions"],releaseReady=False)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("source",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--check-only",action="store_true")
    parser.add_argument("--joint",action="store_true")
    a=parser.parse_args()
    print(pack(validate(a.source,a.out) if a.check_only else run(a.source,a.out,a.joint)).decode())
