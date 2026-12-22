"""Reconcile persisted native source, ERC/DRC, unselected geometry and all pad nets."""
from pathlib import Path
import sys
from native_board import project,plan_native,pack,parse,need,scan


def normalized(obj):
    if isinstance(obj,float):
        return round(obj,7)
    if isinstance(obj,dict):
        return {k:normalized(v) for k,v in obj.items()}
    if isinstance(obj,list):
        return sorted([normalized(v) for v in obj],key=pack)
    return obj


def acceptance(folder):
    def read(name):
        return parse((folder/(name+".json")).read_bytes())
    ref,damaged,after = read("base"),read("damaged"),read("reopen")
    before_layout,layout = read("routed"),read("layout2")
    report,ops = plan_native(damaged)
    need(report==read("run/plan") and project(damaged)==project(read("run/before")),"wrong plan")
    changes = {c["designator"]:c["value"] for c in ref["components"]}
    fault_values = {c["designator"]:c["value"] for c in damaged["components"]}
    targets = sorted(k for k,v in changes.items() if fault_values[k]!=v)
    need(targets and targets==sorted(report["selected"]),"not exact")
    need(scan(project(ref))["action"]==scan(project(after))["action"]=="clean","voltage check")
    for k in ("components","wires","netlist","netLabels","netFlags"):
        need(normalized(ref[k])==normalized(after[k]),"not restored "+k)
    need({x["ref"]:x["props"]["Value"] for x in read("pcbprops")}==changes,"PCB BOM")
    for k in ("components","lines","pads","vias","outline","netNames","counts"):
        need(normalized(before_layout[k])==normalized(layout[k]),"PCB drift "+k)
    nets = {(r["designator"],str(r["pinNumber"])):n
            for n,pins in after["netlist"]["nets"].items() for r in pins}
    pads = {(c["designator"],str(p["padNumber"])):p["net"]
            for c in layout["components"] for p in c["pads"]}
    need(nets==pads and len(nets)==layout["counts"]["pads"],"pad map")
    preview,commit = read("run/preview"),read("run/commit")
    need(preview["dryRun"] and not preview["errors"] and preview["applied"]==0,"dry run")
    need(commit["status"]=="COMMITTED" and commit["applied"]==len(targets) and
         commit["verification"]["passed"] and read("run/sync")["ok"],"transaction")
    saved = read("saves")
    need(saved["sch"] and saved["pcb"] and all(v["ok"] for v in saved["barriers"].values()),"save")
    erc0,erc1 = read("erc0"),read("erc2")
    drc0,drc1 = read("drc2"),read("drc3")
    no_new = normalized(erc0["violations"])==normalized(erc1["violations"])
    drc_ok = drc1["gatePassed"] is True and drc1["detailed"]["totalCount"]==0
    rollback_ok = None
    if (folder/"rollback.json").exists():
        result = read("rollback")
        restored = read("rollback_read")
        need(result["status"]=="ROLLED_BACK" and result["applied"]==1 and
             result["rollback"]["verified"] and result["rollback"]["consistent"] and
             not result["rollback"]["differences"],"rollback failed")
        for k in ("components","wires","netlist","netLabels","netFlags"):
            need(normalized(restored[k])==normalized(after[k]),"rollback drift "+k)
        rollback_ok = True
    return dict(scope="new headless divider fixture, value attributes only",
                rollbackVerified=rollback_ok,ercTypes=erc1["byType"],
                injected=len(targets),detected=len(report["failed"]),corrected=len(ops),
                reopened=True,sourceRestored=True,pcbValuesRestored=True,matchedPads=len(pads),
                tracks=layout["counts"]["lines"],drcBefore=drc0["detailed"]["totalCount"],
                drcAfter=drc1["detailed"]["totalCount"],drcPassed=drc_ok,
                ercBefore=erc0["byRule"],ercAfter=erc1["byRule"],ercUnchanged=no_new,
                ercPassed=erc1["gatePassed"] is True,verifiedRepair=no_new and drc_ok,
                releaseReady=False)


if __name__=="__main__":
    print(pack(acceptance(Path(sys.argv[1]))).decode())
