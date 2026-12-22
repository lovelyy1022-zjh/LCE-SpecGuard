"""Read-only source folder -> new isolated JLCEDA folder -> paired attribute validation."""
import argparse
import hashlib
from pathlib import Path
import re
import shutil
import sys
import uuid

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/"board09"))
from native_board import BoardToolkit,js_ops,pack,parse,need
from accept_board import normalized
from lce_specguard import LcedaCli


def tree(folder):
    result={}
    for p in [folder,*folder.rglob("*")]:
        need(not p.is_symlink() and not (getattr(p.stat(),"st_file_attributes",0)&1024),"linked source")
        if p.is_file():
            result[p.relative_to(folder).as_posix()]=hashlib.sha256(p.read_bytes()).hexdigest()
    return result


def clone(src,out):
    src=Path(src).resolve(strict=True)
    out=Path(out).resolve()
    need(src.suffix==".eprj3" and src.parent not in out.parents and src.parent!=out,"unsafe destination")
    need(src.stem==src.parent.name and list(src.parent.glob("*.eprj3"))==[src],"single folder project only")
    before=tree(src.parent)
    out.mkdir()
    dst=out/("SpecGuard-Copy-"+uuid.uuid4().hex[:10])
    shutil.copytree(src.parent,dst)
    need(tree(dst)==before==tree(src.parent),"source drift")
    doc=dst/(dst.name+".eprj3")
    (dst/src.name).rename(doc)
    (out/"original.json").write_bytes(pack(before))
    return doc


class Copy(BoardToolkit):
    def bind(self,doc):
        self.doc=doc.resolve(strict=True)
        self.store_root=self.doc.parent.parent/"transactions"
        self.boot()
        self.guard()

    def guard(self):
        s=self.session
        need(s.headless and Path(s.project_path).resolve()==self.doc and
             self.doc.stem==self.doc.parent.name and self.doc.stem.startswith("SpecGuard-Copy-"),"not a copy")
        owned=[r for r in self.cli.list_sessions() if r.get("sessionId")==s.session_id]
        need(len(owned)==1 and owned[0]["origin"]=="cli" and owned[0]["headless"] and
             owned[0]["status"]=="alive" and Path(owned[0]["path"]).resolve()==self.doc,"session drift")
        info=self.cli.invoke(s,"check_copy","const p=await eda.dmt_Project.getCurrentProjectInfo();return {name:p.name,id:p.uuid}")
        need(info["name"].strip("/")==self.doc.stem and info["id"]==self.project_id,"wrong project")


def marked(name):
    # Supported library families in this trial. Refuse unknown or fractional codes.
    m=re.fullmatch(r"0603WAF([1-9][0-9]{2})([0-5])T5E",name)
    if m:
        ohms=int(m[1])*10**int(m[2])
        return f"{ohms/1000:g}kΩ" if ohms>=1000 else f"{ohms}Ω"
    return {"CL10B103KB8NNNC":"10nF","CL10B104KB8NNNC":"100nF","CL10A106KP8NNNC":"10uF"}.get(name)


def diagnose(snapshot):
    checked,unknown,edits=[],[],{}
    nets=snapshot["netlist"]["nets"]
    for c in snapshot["components"]:
        r=c["designator"]
        if not re.fullmatch("[RC][0-9]+",r):
            continue
        v=marked(c["componentName"])
        nodes=[n for n,pins in nets.items() for p in pins if p["designator"]==r]
        if not v or len(set(nodes))!=2 or c["pinCount"]!=2 or c["footprint"].find("0603")<0:
            unknown.append(r)
            continue
        checked.append(r)
        if c["value"]!=v:
            edits[r]=dict(value=v,nets=nodes,part=c["componentName"])
    return dict(checked=sorted(checked),unknown=sorted(unknown),edits=edits)


def record(out,key,data):
    with (out/(key+".json")).open("xb") as f:
        f.write(pack(data))
    return data


def capture(tk,out):
    tk.guard()
    for key,fn in [("sch",tk.sch_read),("pcb",tk.pcb_read),("erc",tk.erc_check),("drc",tk.drc_check)]:
        record(out,key,fn())
    props=tk.cli.invoke(tk.session,"pcb_values",js_ops.op("""
        await openDoc(A.pcbUuid);
        const parts=await eda.pcb_PrimitiveComponent.getAll();
        return parts.map(c=>({ref:c.designator,value:(c.otherProperty||{}).Value||null}));"""),
        dict(pcbUuid=tk.pcb_uuid))
    record(out,"values",{p["ref"]:p["value"] for p in props})


def patch(tk,out,edits,undo=False):
    tk.guard()
    out.mkdir()
    ops=[dict(op="set_param",designator=r,properties={"Value":v}) for r,v in edits.items()]
    need(0<len(ops)<=2,"scope")
    before=tk.sch_read()
    pre=record(out,"preview",tk.apply_schematic_patch(ops,dry_run=True))
    need(pre["dryRun"] and not pre["errors"] and pre["applied"]==0,"preview")
    tk.guard()
    need(normalized(before["components"])==normalized(tk.sch_read()["components"]),"preflight drift")
    result=record(out,"transaction",tk.apply_schematic_patch(ops,rollback_after_verify=undo))
    if undo:
        need(result["status"]=="ROLLED_BACK" and result["rollback"]["verified"] and
             result["rollback"]["consistent"],"failed rollback")
        snap=record(out,"restored",tk.sch_read())
        for field in ("components","netlist","wires","netLabels","netFlags"):
            need(normalized(before[field])==normalized(snap[field]),"rollback mismatch")
        return
    need(result["status"]=="COMMITTED" and result["verification"]["passed"],"transaction")
    tk.guard()
    ticket=result["transactionId"]
    tk.capture_pcb_baseline(ticket)
    need(record(out,"sync",tk.pcb_import_changes(ticket))["ok"],"PCB import")
    tk.guard()
    saved=record(out,"persist",tk.cli.invoke(tk.session,"copy_save",js_ops.op("""
        if((await eda.dmt_Project.getCurrentProjectInfo()).uuid!==A.projectId)throw Error("copy drift");
        await openDoc(A.pageUuid);
        const sch=await eda.sch_Document.save();
        await openDoc(A.pcbUuid);
        return {sch,pcb:await eda.pcb_Document.save(),barriers:await barriers(A.projectId)};
        """),dict(pageUuid=tk.page_uuid,pcbUuid=tk.pcb_uuid,projectId=tk.project_id)))
    need(saved["sch"] and saved["pcb"] and all(v["ok"] for v in saved["barriers"].values()),"persist")
    capture(tk,out)


def electrical(snapshot):
    """Post-trial, ideal timing and RC checks. Resolve component roles from chip pins."""
    import math
    from eagle_root import amount
    nets=snapshot["netlist"]["nets"]
    pins={(x["designator"],str(x["pinNumber"])):n for n,items in nets.items() for x in items}
    components={c["designator"]:c for c in snapshot["components"]}
    def val(kind,a,b):
        r,=[r for r in components if re.fullmatch(kind+"[0-9]+",r) and
            {pins[r,"1"],pins[r,"2"]}=={a,b}]
        return amount(components[r]["value"].removesuffix("Ω"))
    timer,=[r for r,c in components.items() if c["componentName"]=="TLC555IDR" and
            pins[r,"2"]==pins[r,"6"]=="LFO_T"]
    discharge=pins[timer,"7"]
    timing=pins[timer,"6"]
    ra=val("R",pins[timer,"8"],discharge)
    rb=val("R",discharge,timing)
    cap=val("C",timing,pins[timer,"1"])
    chip,=[r for r,c in components.items() if c["componentName"]=="DW01"]
    rail=pins[chip,"5"]
    series=val("R","VBAT",rail)
    bypass=val("C",rail,pins[chip,"6"])
    return dict(idealPeriodSeconds=round(math.log(2)*(ra+2*rb)*cap,8),
                idealFilterHz=round(1/(2*math.pi*series*bypass),3))


def acceptance(src,out):
    def read(name):
        return parse((out/(name+".json")).read_bytes())
    need(read("original")==tree(src),"original changed")
    sch,pcb,values=read("base/sch"),read("base/pcb"),read("base/values")
    erc=read("base/erc")
    plan=diagnose(read("injected/sch"))
    need(normalized(plan)==normalized(read("plan")) and not diagnose(sch)["edits"] and not plan["unknown"],"diagnosis")
    delta={r for r,v in read("injected/values").items() if v!=values[r]}
    need(delta==set(plan["edits"])=={"R8","C6"},"fault set")
    undo=read("undo/transaction")
    need(undo["status"]=="ROLLED_BACK" and undo["rollback"]["verified"] and
         undo["rollback"]["consistent"],"rollback evidence")
    for k in ("components","netlist","wires","netLabels","netFlags"):
        for stage in ("undo/restored","fixed/sch","again/sch"):
            need(normalized(sch[k])==normalized(read(stage)[k]),"schematic drift "+k)
    for stage in ("injected","fixed"):
        pre=read(stage+"/preview")
        txn=read(stage+"/transaction")
        saved=read(stage+"/persist")
        need(pre["dryRun"] and not pre["errors"] and not pre["applied"] and
             txn["status"]=="COMMITTED" and txn["applied"]==2 and txn["verification"]["passed"]
             and read(stage+"/sync")["ok"] and saved["sch"] and saved["pcb"] and
             all(v["ok"] for v in saved["barriers"].values()),"persistence evidence")
    nets={(pin["designator"],str(pin["pinNumber"])):n for n,pins in sch["netlist"]["nets"].items() for pin in pins}
    pads={(c["designator"],str(p["padNumber"])):p["net"] for c in pcb["components"] for p in c["pads"]}
    need(len(pads)==pcb["counts"]["pads"] and {k:v for k,v in pads.items() if v}==nets,"pad net mismatch")
    drc=[]
    for name in ("base","injected","fixed","again"):
        layout=read(name+"/pcb")
        for field in ("components","counts","lines","netNames","outline","pads","vias"):
            need(normalized(pcb[field])==normalized(layout[field]),"layout drift "+field)
        actual=read(name+"/values")
        if name!="injected":
            need(values==actual,"board value drift")
        sch_values={c["designator"]:c["value"] for c in read(name+"/sch")["components"]}
        need(actual==sch_values,"SCH/PCB mismatch")
        review=read(name+"/drc")
        drc.append(review["detailed"]["totalCount"])
        need(review["gatePassed"] and drc[-1]==0,"DRC")
    for c in read("injected/sch")["components"]:
        original,=[x for x in sch["components"] if x["designator"]==c["designator"]]
        if c["designator"] in delta:
            original["value"]=c["value"]
            original["otherProperty"]["Value"]=c["value"]
        need(c==original,"unexpected injected field")
    need(sch["netlist"]["nets"]==read("injected/sch")["netlist"]["nets"],"injected network drift")
    probes={k:electrical(read(k+"/sch")) for k in ("base","injected","fixed","again")}
    need(probes["base"]==probes["fixed"]==probes["again"] and
         all(v!=probes["injected"][k] for k,v in probes["base"].items()),"probe drift")
    end=read("again/erc")
    need(normalized(erc["violations"])==normalized(end["violations"]),"ERC changed")
    return dict(scope="existing folder project copy; library identity vs value only",counts=pcb["counts"],
                checked=len(plan["checked"]),injected=len(delta),corrected=len(delta),connectedPads=len(nets),
                originalUnchanged=True,rollback=True,unchangedGeometry=True,reopened=True,postHocProbes=probes,
                drc=drc,erc=end["byRule"],ercTypes=end["byType"],ercGate=end["gatePassed"],releaseReady=False)


def run(source,out):
    cli=LcedaCli(tmp=out.parent/(out.name+"-cli"))
    listing=cli.run(["session","list"])
    need(listing.get("ok") and all(x.get("status")=="closed" for x in listing["value"]),"close live sessions first")
    doc=clone(source,out)
    session=cli.open(doc)
    try:
        tk=Copy(session,cli)
        tk.bind(doc)
        (out/"base").mkdir()
        capture(tk,out/"base")
        base=parse((out/"base/sch.json").read_bytes())
        check=diagnose(base)
        need(len(base["components"])==31 and len(check["checked"])==19 and
             not check["edits"] and not check["unknown"] and
             {c["designator"]:c["value"] for c in base["components"] if c["designator"] in ("R8","C6")}
             =={"R8":"220kΩ","C6":"100nF"},"not the expected 555 regression board")
        patch(tk,out/"undo",{"R8":"221kΩ"},True)
        patch(tk,out/"injected",{"R8":"47kΩ","C6":"1nF"})
        report=record(out,"plan",diagnose(tk.sch_read()))
        patch(tk,out/"fixed",{k:v["value"] for k,v in report["edits"].items()})
    finally:
        cli.close(session)
        need(tree(source.parent)==parse((out/"original.json").read_bytes()),"source drift")
    session=cli.open(doc)
    try:
        tk=Copy(session,cli)
        tk.bind(doc)
        (out/"again").mkdir()
        capture(tk,out/"again")
    finally:
        cli.close(session)
    return acceptance(source.parent,out)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description="555 regression on a new folder copy only")
    parser.add_argument("source",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--check-only",action="store_true")
    args=parser.parse_args()
    result=acceptance(args.source.parent,args.out) if args.check_only else run(args.source,args.out)
    print(pack(result).decode())
