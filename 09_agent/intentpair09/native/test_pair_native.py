"""Offline dependency and receipt tests. No native sessions or paid calls."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from pair_base import HERE
from pair_policy import partition,authorize,challenges,seal,confirm,inspect,expected_state
from pair_verify import summarize,independently_match
from loop_gate import project


def action(ref,old,new,pin="1"):
    return dict(ref=ref,pin=pin,old=old,new=new)


def plan(actions,issues=()):
    ready,held=partition(actions,issues)
    return dict(ready=ready,held=held,objections=list(issues),linked=20)


def test_transitive_dependencies_and_subset():
    a,b,c,d=[action("A","","N1"),action("B","N1","N2"),action("C","N2","N3"),
             action("D","","N4")]
    p=plan([c,d,b,a])
    assert p["ready"]==[[d],[a,b,c]]
    for sub in ([a],[b,c],[d,c]):
        assert authorize(p,sub,seal(p))=="dependent"
    assert authorize(p,[d],seal(p))=="allowed"
    assert authorize(p,[a,b,c],seal(p))=="allowed"
    assert authorize(p,[a,b,c,d],seal(p))=="allowed"
    assert authorize(p,[a,a],seal(p))=="overlap"
    assert authorize(p,[d],"old")=="stale"
    assert authorize(p,[dict(d,old="other")],seal(p))=="foreign"
    with pytest.raises(ValueError):
        partition([a,a],[])


def test_overlap_propagates_across_group():
    a,b,c=action("A","","GND"),action("B","GND","DATA"),action("D","","CLK")
    p=plan([a,b,c],[action("X","GND","V")])
    assert p["ready"]==[[c]] and p["held"]==[[a,b]]
    assert authorize(p,[b],seal(p))=="quarantined"
    assert "quarantined" in challenges(p)
    p=plan([a,b,c],[action("D","F","R","2")])
    assert p["held"]==[[c]]


def miniature():
    parts=[]
    attrs=[]
    rows=[]
    nets={}
    pads=[]
    for idx,net in enumerate(("SDA","SDA","CLK")):
        ref="X"+str(idx)
        uid="u"+str(idx)
        pid="e"+str(idx)
        attrs.append(dict(designator=ref,uniqueId=uid))
        leads=[]
        for pin,target in (("1",net),("2","VCC")):
            leads.append(dict(padNumber=pin,net=target))
            pads.append(dict(leads[-1],primitiveId=pid+"p"+pin,componentId=pid))
            member=dict(designator=ref,pinNumber=pin)
            rows.append(dict(member,net=target,pinName=pin,uniqueId=uid))
            nets.setdefault(target,[]).append(member)
        parts.append(dict(designator=ref,primitiveId=pid,pads=leads))
    pcb=dict(components=parts,pads=pads,lines=[dict(net=k) for k in nets],netNames=list(nets),
             outline=[],vias=[],counts=dict(arcs=0))
    sch=dict(components=[],wires=[],netFlags=[],netLabels=[],netlist=dict(rows=rows,nets=nets))
    return dict(sch=sch,pcb=pcb,attrs=attrs,sc=[],pours=[],
                erc=dict(totalCount=0,violations=[]),drc=dict(detailed=dict(totalCount=0,violations=[])))


def damaged():
    s=miniature()
    for p in [action("X0","SDA",""),action("X1","SDA",""),action("X2","CLK","")]:
        s=project(s,p,True)
    return s


def test_selective_rollback_never_discards_first_group():
    origin=damaged()
    first,pair=inspect(origin)["ready"]
    accepted=expected_state(origin,first)
    check=confirm(origin,accepted,first)
    assert check["ready"]==[pair]
    rejected=expected_state(accepted,pair[:-1])
    with pytest.raises(ValueError):
        confirm(accepted,rejected,pair)
    with pytest.raises(ValueError):
        confirm(accepted,rejected,pair[:-1])
    assert inspect(accepted)==check and inspect(origin)!=check
    final=expected_state(accepted,pair)
    assert not confirm(accepted,final,pair)["ready"]
    assert final==miniature()


def test_unselected_geometry_and_reverse_index():
    s=damaged()
    first=inspect(s)["ready"][0]
    state=expected_state(s,first)
    for key in ("extra","lost","reversed"):
        other=deepcopy(state)
        if key=="extra":
            other["pcb"]["lines"].append(dict(net="VCC"))
        elif key=="lost":
            other["pcb"]["pads"].pop(0)
        else:
            other["sch"]["netlist"]["nets"]["CLK"]=[]
        with pytest.raises(ValueError):
            confirm(s,other,first)


def test_challenges_are_decisions_only():
    p=inspect(damaged())
    before=seal(p)
    assert set(challenges(p))=={"overlap","stale","foreign","dependent"}
    assert seal(p)==before
    request=deepcopy(p["ready"][0])
    p["linked"]+=1
    assert authorize(p,request,before)=="stale"


def test_summary_excludes_the_partial_attempt_from_accepted_total():
    r=json.loads((HERE/"summary.json").read_bytes())
    assert summarize(r["cases"],r["supplementalReplay"])==r
    candidates=[case for case in r["cases"] if case["rollback"]]
    assert len(candidates)==1
    trial=candidates[0]
    before,negative,after=trial["steps"]
    assert negative["rollback"] and negative["selected"]>negative["persisted"]>0
    assert negative["retained"]==before["retained"]>0
    assert negative["residual"]==before["residual"]>negative["trialResidual"]
    assert after["retained"]==trial["sites"] and not after["residual"]
    assert trial["final"]==trial["baseline"]
    assert all(case["objections"]==case["objectionsPreserved"] for case in r["cases"])
    with pytest.raises(ValueError):
        summarize(r["cases"]+r["cases"][:1])
    with pytest.raises(ValueError):
        summarize(r["cases"],r["cases"][0])


def test_supplement_has_independent_acceptance_denominator():
    r=json.loads((HERE/"summary.json").read_bytes())
    s=r["supplementalReplay"]
    assert s["status"]=="complete" and s["accepted"]==s["sites"]==3
    assert s["final"]==s["baseline"] and s["unselectedStable"]
    assert r["sites"]==sum(row["sites"] for row in r["cases"])
    for broken in (dict(s,unselectedStable=False),dict(s,residual=1),dict(s,restarts=0)):
        with pytest.raises(ValueError):
            summarize(r["cases"],broken)


def test_wrong_rollback_parent_loses_prior_approval():
    changes=[action("X0","SDA",""),action("X1","SDA",""),action("X2","CLK","")]
    initial=damaged()
    first=inspect(initial)["ready"][0]
    approved=expected_state(initial,first)
    assert independently_match(miniature(),approved,changes,first,[])==2
    with pytest.raises(ValueError):
        independently_match(miniature(),initial,changes,first,[])
    corrupt=deepcopy(approved)
    corrupt["pcb"]["vias"].append(dict(x=1,y=2))
    with pytest.raises(ValueError):
        independently_match(miniature(),corrupt,changes,first,[])


def test_reject_changed_restart_or_decision(monkeypatch):
    import pair_run
    record=dict(index=1,retained=[action("X2","","CLK")])
    journal={"decision1.json":deepcopy(record),
             "restart1.json":dict(exit=75,decision=seal(record))}

    class Event:
        def __init__(self,name):
            self.name=name

        def __truediv__(self,name):
            return Event(name)

        def exists(self):
            return self.name in journal

    monkeypatch.setattr(pair_run,"load",lambda p:journal[p.name])
    job=Event("")
    pair_run.persist(job,1,record)
    for key in ("apply1","cold1","restore1"):
        with pytest.raises(ValueError,match="missing committed stage"):
            pair_run.stage(job,key,"stale",b"","")
    journal["restart1.json"]["decision"]="unrelated"
    with pytest.raises(ValueError,match="stale restart"):
        pair_run.persist(job,1,record)
    journal["decision1.json"]["retained"]=[]
    with pytest.raises(ValueError,match="changed admission"):
        pair_run.persist(job,1,record)
