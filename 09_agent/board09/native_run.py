"""Native fixture runner. Always creates a new project in a blank headless session."""
import argparse
from pathlib import Path
import sys
import uuid
from native_board import HERE,BoardToolkit,execute,pack,need
from lce_specguard import LcedaCli,js_ops
from accept_board import acceptance
sys.path.insert(0,str(HERE.parents[1]/"tests"/"cases"))
from builder import CaseBuilder


def record(out,key,value):
    with (out/(key+".json")).open("xb") as file:
        file.write(pack(value))


def route(tk,pcb):
    need(not pcb["lines"] and pcb["counts"]["pads"]==8,"expected blank layout with eight pads")
    tracks = []
    for net in ("VA","VB","VIN","GND"):
        (x,y),(u,v) = sorted((p["x"],p["y"]) for p in pcb["pads"] if p["net"]==net)
        if net in ("VIN","GND"):
            need(y==v and u>x,"unknown placement")
            h = y+(-60 if net=="VIN" else 60)
            path = [(x,y),(x,h),(u,h),(u,v)]
        else:
            need(y>v and y-v>u-x>0,"unknown placement")
            path = [(x,y),(u,y-(u-x)),(u,v)]
        tracks.extend(dict(net=net,start=a,end=b) for a,b in zip(path,path[1:]))
    tk.guard()
    tk._assert_write_allowed("route_blank_fixture")
    code = js_ops.op("""
    await openDoc(A.pcbUuid);
    if ((await eda.dmt_Project.getCurrentProjectInfo()).uuid!==A.projectId)throw Error("identity");
    const result=[];
    for(const t of A.tracks){
      const line=await eda.pcb_PrimitiveLine.create(t.net,1,...t.start,...t.end,8);
      if(!line||!line.primitiveId)throw Error("track");
      result.push(line.primitiveId);
    }
    return {result,saved:await eda.pcb_Document.save(),barriers:await barriers(A.projectId)};
    """)
    return tk.cli.invoke(tk.session,"fixture_route",code,dict(projectId=tk.project_id,
                         pcbUuid=tk.pcb_uuid,tracks=tracks))


def create(cli,session,out):
    name = "SpecGuard-Board-"+uuid.uuid4().hex[:9]
    record(out,"requested",{"name":name})
    p = cli.invoke(session,"create_independent","""
      const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
      const start=Date.now();
      while(Date.now()-start<60000){
          if(await eda.dmt_Project.getCurrentProjectInfo())break;
          await sleep(400);
      }
      const name=__CLI__.args.name;
      const id=await eda.dmt_Project.createProject(name,name,undefined,undefined,'Independent board test');
      if(!id) throw Error('create failed');
      await eda.dmt_Project.waitForReady(undefined,60000);
      await sleep(1200);
      await eda.dmt_Project.openProject(id);
      await eda.dmt_Project.waitForReady(id,60000);
      await sleep(1500);
      const p=await eda.dmt_Project.getCurrentProjectInfo();
      if(!p||p.uuid!==id)throw Error('identity');
      return {uuid:id,name:p.name};""",dict(name=name),timeout_ms=420000)
    need(p["name"].strip("/")==name,"new project not selected")
    record(out,"sandbox",p)
    builder = CaseBuilder(cli,session.session_id,logger=lambda msg:None)
    builder.project_uuid,builder.project_name = p["uuid"],name
    board = builder.create_board()
    need(board["partCount"]==0,"not blank")
    record(out,"board",board)
    builder.attach()
    builder.tk.store_root = out/"transactions"
    for i in range(4):
        builder.place_all([dict(designator=f"R{11+i}",keyword="0603WAF4701T5E" if i<2 else "0603WAF5101T5E",
            props={"Value":"4.7k" if i<2 else "5.1k"},x=350+350*(i//2),y=500+180*(i%2),role="divider")])
    for i,nets in enumerate([("VIN","VA"),("VA","GND"),("VIN","VB"),("VB","GND")]):
        for j,net in enumerate(nets,1):
            builder.label_pin_outward(f"R{11+i}",str(j),net,stub=45)
    tk = BoardToolkit(session,cli)
    tk.store_root = out/"transactions"
    tk.boot()
    need(tk.project_id==p["uuid"],"project drift")
    tk.guard()
    record(out,"base",tk.sch_read())
    record(out,"erc0",tk.erc_check())
    need(tk.pcb_read()["counts"]["components"]==0,"existing layout")
    for ref,value in [("R12","22k"),("R13","1k")]:
        tk.sch_update_component(ref,{"Value":value})
    record(out,"damaged",tk.sch_read())
    tk.guard()
    tk._assert_write_allowed("fixture_initialization")
    init = cli.invoke(session,"initialize_blank_layout",js_ops.op(js_ops.PCB_IMPORT_CHANGES),
                      dict(projectId=tk.project_id,pcbUuid=tk.pcb_uuid))
    need(init["ok"],"initial sync")
    record(out,"route",route(tk,tk.pcb_read()))
    record(out,"routed",tk.pcb_read())
    record(out,"drc2",tk.drc_check())
    return tk,name


def run(out,rollback_probe=False):
    out.mkdir()
    cli = LcedaCli(tmp=out/"calls")
    session = cli.open_blank()
    try:
        need(session.headless,"not a sandbox")
        tk,name = create(cli,session,out)
        execute(tk,out/"run")
        tk.guard()
        saved = cli.invoke(session,"fixture_save",js_ops.op("""
            await openDoc(A.pageUuid);
            const sch=await eda.sch_Document.save();
            await openDoc(A.pcbUuid);
            const pcb=await eda.pcb_Document.save();
            return {sch,pcb,barriers:await barriers(A.projectId)};
            """),dict(projectId=tk.project_id,pageUuid=tk.page_uuid,pcbUuid=tk.pcb_uuid))
        record(out,"saves",saved)
        pid = tk.project_id
    finally:
        cli.close(session)
    session = cli.open_project(name,headless=True)
    try:
        tk = BoardToolkit(session,cli)
        tk.store_root = out/"transactions"
        tk.boot()
        need(tk.project_id==pid,"reopen drift")
        tk.guard()
        for label,fn in [("reopen",tk.sch_read),("layout2",tk.pcb_read),
                         ("erc2",tk.erc_check),("drc3",tk.drc_check)]:
            record(out,label,fn())
        props = cli.invoke(session,"fixture_properties",js_ops.op("""
            await openDoc(A.pcbUuid);
            const comps=await eda.pcb_PrimitiveComponent.getAll();
            return comps.map(c=>({ref:c.designator,props:c.otherProperty}));"""),dict(pcbUuid=tk.pcb_uuid))
        record(out,"pcbprops",props)
        result = acceptance(out)
        if rollback_probe:
            tk.guard()
            ops = [dict(op="set_param",designator="R11",properties={"Value":"4.70k"})]
            record(out,"rollback",tk.apply_schematic_patch(ops,rollback_after_verify=True))
            record(out,"rollback_read",tk.sch_read())
            result = acceptance(out)
        return result
    finally:
        cli.close(session)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description="Create a new local JLCEDA fixture, never edit an existing design")
    parser.add_argument("--new-fixture",required=True,type=Path)
    parser.add_argument("--rollback-probe",action="store_true",help="Also change one attribute and undo it")
    args = parser.parse_args()
    print(pack(run(args.new_fixture,args.rollback_probe)).decode())
