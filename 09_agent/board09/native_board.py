"""JLCEDA Pro adapter for a newly provisioned, isolated two-divider board only."""
import sys
from pathlib import Path
from board_scan import HERE, scan, need, parse, pack
sys.path.insert(0,str(HERE.parents[1]/"src"))
from lce_specguard import AgentToolkit, js_ops
from fixtures_board import item

RESERVED = set("Symbol SymbolName Device DeviceName Devices Footprint FootprintName Footprints".split())|{"Unique ID"}
BOM = {"0603WAF4701T5E":"4.7k","0603WAF5101T5E":"5.1k"}


def project(snapshot):
    wires = {}
    for net,pins in snapshot["netlist"]["nets"].items():
        for p in pins:
            key = p["designator"],str(p["pinNumber"])
            need(key not in wires,"duplicate pin")
            wires[key] = net
    parts = {}
    for c in snapshot["components"]:
        ref = c["designator"]
        need(ref not in parts and c["componentName"] in BOM and c["value"].endswith("k"),"fixture scope")
        parts[ref] = dict(kind="R",nodes=[wires[ref,str(i)] for i in (1,2)],package="0603",
                          tol=.01,value=1000*float(c["value"][:-1]))
    need(len(parts)==4 and len(wires)==8 and set(wires.values())=={"VIN","VA","VB","GND"},"fixture shape")
    return dict(parts=parts,rails={"VIN":5,"GND":0},loads={},
        checks={n:dict(node=n,mode="volts",min=2.4,max=2.6) for n in ("VA","VB")},
        stock={v:item("R",1000*float(v[:-1]),"0603") for v in BOM.values()})


def plan_native(snapshot):
    board = project(snapshot)
    report = scan(board)
    ops = []
    for ref,value in report.get("selected",{}).items():
        c, = [c for c in snapshot["components"] if c["designator"]==ref]
        need(BOM[c["componentName"]]==value,"part replacement required, refusing label-only edit")
        ops.append(dict(op="set_param",designator=ref,properties={"Value":value}))
    return report,ops


class BoardToolkit(AgentToolkit):
    def guard(self):
        info = self.cli.invoke(self.session,"fixture_identity",
            "const p=await eda.dmt_Project.getCurrentProjectInfo();return {id:p.uuid,name:p.name};")
        need(info["id"]==self.project_id and info["name"].strip("/").startswith("SpecGuard-Board-"),
             "target is not the isolated fixture")

    def sch_update_component(self,designator_or_id,properties):
        self.guard()
        self._assert_write_allowed("sch_update_component")
        need(set(properties)=={"Value"},"value correction only")
        pid = self._resolve_component_id(designator_or_id)
        code = js_ops.op("""
        const identity = {projectId:A.projectId,schematicName:A.schematicName,pageName:A.pageName,primitiveId:A.primitiveId};
        if((await eda.dmt_Project.getCurrentProjectInfo()).uuid!==A.projectId)throw Error("project drift");
        const before = must(await eda.sch_SourcePrimitiveComponent.get(identity),"read").properties;
        const props=Object.fromEntries(Object.entries(before).filter(([k])=>!A.reserved.includes(k)));
        props.Value=A.value;
        must(await eda.sch_SourcePrimitiveComponent.update({...identity,properties:props}),"update");
        const after = must(await eda.sch_SourcePrimitiveComponent.get(identity),"verify").properties;
        const barrier=await barriers(A.projectId);
        return {before,after,barriers:barrier};
        """)
        r = self._call("fixture_update",code,{**self._identity(),"primitiveId":pid,
                        "reserved":sorted(RESERVED),"value":properties["Value"]})
        need(r["after"]==dict(r["before"],**properties),"unexpected source edit")
        need(r["barriers"]["persist"]["ok"] and r["barriers"]["consistent"]["ok"],"barrier")
        return r


def execute(tk,folder):
    """Requires a bound, disposable BoardToolkit. No live project discovery or fallback."""
    tk.guard()
    folder.mkdir()
    def record(name,data):
        (folder/(name+".json")).write_bytes(pack(data))
        return data
    before = record("before",tk.sch_read())
    report,ops = plan_native(before)
    record("plan",report)
    need(ops,"no unique repair")
    dry = record("preview",tk.apply_schematic_patch(ops,dry_run=True))
    need(dry.get("dryRun") is True and not dry.get("errors"),"preflight")
    tk.guard()
    need(project(tk.sch_read())==project(before),"board changed")
    result = record("commit",tk.apply_schematic_patch(ops))
    need(result.get("status")=="COMMITTED" and result["verification"]["passed"],"commit not verified")
    ticket = result["transactionId"]
    after = record("after",tk.sch_read())
    need(scan(project(after))["action"]=="clean","failed electrical review")
    tk.guard()
    tk.capture_pcb_baseline(ticket)
    record("sync",tk.pcb_import_changes(ticket))
    record("layout",tk.pcb_read())
    record("erc",tk.erc_check())
    record("drc",tk.drc_check())
    return report["selected"]
