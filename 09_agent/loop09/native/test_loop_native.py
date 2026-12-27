"""Synthetic unit checks and aggregate arithmetic. Never start native sessions."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from loop_inject import HERE,records
from loop_gate import scan,project,same_readback,confirm,objections
from loop_verify import summarize,verify_objections


def board():
    attrs=[]
    components=[]
    pads=[]
    rows=[]
    nets={}
    for i in range(2):
        tag=dict(designator=f"X{i}",uniqueId=f"uid{i}")
        attrs.append(tag)
        primitive=f"e{i}"
        local=[]
        for pin,net in enumerate([f"N{i}","GND"],1):
            local.append(dict(padNumber=pin,net=net))
            pads.append(dict(local[-1],componentId=primitive,primitiveId=f"{primitive}p{pin}"))
            rows.append(dict(tag,pinNumber=str(pin),net=net,pinName=str(pin)))
            nets.setdefault(net,[]).append(dict(designator=tag["designator"],pinNumber=str(pin)))
        components.append(dict(designator=tag["designator"],primitiveId=primitive,pads=local))
    pcb=dict(components=components,pads=pads,lines=[dict(net=k) for k in nets],netNames=list(nets),
             outline=[],vias=[],counts=dict(arcs=0))
    schematic=dict(components=[],wires=[],netFlags=[],netLabels=[],netlist=dict(rows=rows,nets=nets))
    return dict(pcb=pcb,sch=schematic,attrs=attrs,sc=[],pours=[],
                erc=dict(totalCount=0,violations=[]),drc=dict(detailed=dict(totalCount=0,violations=[])))


def damage():
    first=dict(ref="X0",pin="1",old="N0",new="")
    second=dict(ref="X1",pin="1",old="N1",new="GND")
    return project(project(board(),first,True),second)


def test_joint_progress():
    s=damage()
    assert not scan(board())["actions"]
    result=scan(s)
    assert result["linked"]==4 and len(result["actions"])==2
    assert result["actions"][0]["old"]=="GND"
    for n in [1,0]:
        op=scan(s)["actions"][0]
        repaired=project(s,op)
        assert len(confirm(s,repaired,op)["actions"])==n
        s=repaired
    same_readback(board(),s)


def test_reject_cross_document_ambiguity():
    s=damage()
    s["sch"]["netlist"]["rows"][0]["uniqueId"]="different"
    assert [a["ref"] for a in scan(s)["actions"]]==["X1"]
    s["pcb"]["components"][1]["pads"][0]["net"]=""
    assert not scan(s)["actions"]


def test_no_guess_without_a_sibling():
    s=damage()
    s=project(s,dict(ref="X0",pin="2",old="GND",new=""),True)
    assert scan(s)["blocked"]==2
    assert len(scan(s)["actions"])==1


def test_reject_collateral_change():
    s=damage()
    step=scan(s)["actions"][0]
    after=project(s,step)
    after["pcb"]["lines"].pop()
    with pytest.raises(ValueError):
        confirm(s,after,step)
    with pytest.raises(ValueError):
        project(s,dict(step,old="wrong"))


def test_marker_rounding_scope():
    a=board()
    a["drc"]["detailed"]=dict(totalCount=1,violations=[
        dict(errorType="No Connection",obj1="pad",position=dict(x=2.3,y=1))])
    b=deepcopy(a)
    mark=b["drc"]["detailed"]["violations"][0]
    mark["position"]["x"]=2.314
    assert same_readback(a,b)
    mark["obj1"]="another"
    with pytest.raises(ValueError):
        same_readback(a,b)


def test_public_sources():
    data=records()
    assert len({r["sha256"] for r in data.values()})==len(data)
    assert all(len(r["sha256"])==len(r["licenseDigest"])==64 for r in data.values())


def test_isolation_keeps_foreign_alias_untouched():
    s=board()
    net=s["sch"]["netlist"]
    # For X0 both PCB pads carry EARTH while both schematic leads point to N0.
    x0=net["nets"]["GND"].pop(0)
    net["nets"]["N0"].append(x0)
    net["rows"][1]["net"]="N0"
    for i in range(2):
        s["pcb"]["components"][0]["pads"][i]["net"]="EARTH"
        s["pcb"]["pads"][i]["net"]="EARTH"
    s=project(s,dict(ref="X1",pin="1",old="N1",new=""),True)
    group=objections(s,scan(s))
    assert len(group)==2
    verify_objections(s,group)
    after=project(s,scan(s)["actions"][0])
    verify_objections(after,group)
    after["pcb"]["components"][0]["pads"][0]["net"]="other"
    with pytest.raises(ValueError):
        verify_objections(after,group)
    clash=project(s,dict(ref="X1",pin="1",old="",new="EARTH"))
    with pytest.raises(ValueError):
        objections(clash,scan(clash))


def test_report_reconcilable_without_private_files():
    report=json.loads((HERE/"summary.json").read_bytes())
    rows=report["cases"]
    assert report==summarize(rows,report["probe"],report["postHocIsolation"])
    assert report["projects"]==3 and report["sites"]==6
    assert report["history"]==dict(priorDualDocument=7,priorBoardOnly=2)
    assert report["combinedProjects"]==12
    assert report["probe"]["rollback"] and not report["probe"]["recovered"]
    assert report["probe"]["residuals"]==[1]
    assert report["postHocIsolation"]["preservedObjections"]==3
    assert report["recovered"]==sum(r["recovered"] for r in rows)
    with pytest.raises(ValueError):
        summarize(rows+rows[:1])


def test_cannot_mix_probe_and_primary():
    data=json.loads((HERE/"summary.json").read_bytes())
    with pytest.raises(ValueError):
        summarize(data["cases"],data["cases"][0])
    with pytest.raises(ValueError):
        summarize(data["cases"],secondary=dict(data["postHocIsolation"],preservedObjections=1))
