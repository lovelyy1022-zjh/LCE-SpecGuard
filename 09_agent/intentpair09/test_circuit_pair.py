"""Offline synthetic RC, collateral-change, peer and arm-isolation tests."""
from math import pi
from pathlib import Path
import sys
from xml.etree import ElementTree as ET
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import pair_inputs
import cf_audit as cf
import circuit_pair as joint
from pair_score import measure
from reblind09.test_reblind_equivalence import fixture,raw


def test_rc_reduction_and_open():
    edges={"R1":("R",("A","B"),1000),"R2":("R",("A","C"),2000),
           "R3":("R",("B","C"),3000),"C1":("C",("A","B"),1000)}
    for hz in [1e3,1e6]:
        t=cf.sweep(edges,hz)
        expected=lambda g:abs(g+.0002+2j*pi*hz*1e-9)
        assert t["R1"]==pytest.approx([expected(g) for g in [.001,0,.002,.0005]])
        assert t["C1"][1]==pytest.approx(.0012)
        assert t["C1"][2]<t["C1"][0]<t["C1"][3]


def test_bridge_isolated_and_disconnected():
    edges={("A","B"):1,("A","C"):1,("B","C"):1,("B","D"):1,("C","D"):1,
           ("X","Y"):100,("D","E"):2}
    assert cf.admittance(edges,("A","D"))==pytest.approx(1.)
    assert cf.admittance(edges,("X","Y"))==0
    with pytest.raises(ArithmeticError):
        cf._solve([[0]], [1])


def test_bus_and_bypass_are_separate():
    chip=("IC","",[("SCL","clk"),("SDA","data")])
    a={"R1":("R",("3V3","clk"),2200)}
    assert cf.constraints([chip],a,{},)[0]=={"unpaired bus bias"}
    a["R2"]=("R",("3V3","data"),100000)
    assert cf.constraints([chip],a,{})[0]=={"unbalanced bus bias"}
    a["R2"]=("R",("3V3","data"),2200)
    assert not cf.constraints([chip],a,{})[0]


def test_independent_reparse():
    doc=fixture(("R1",))
    initial=raw(doc)
    report=cf.inspect(initial,initial)
    assert not report["veto"] and report["measured"]==1 and report["scenarios"]==6
    c=doc["brd"].find(".//signal")
    c.remove(c.find("contactref"))
    assert "new unverifiable passive" in cf.inspect(initial,raw(doc))["veto"]


def test_timer_stub():
    doc={"brd":ET.fromstring('<board><signals><signal name="osc"><contactref/><wire/></signal></signals></board>')}
    ic=("NE555","",[("CONT","osc")])
    assert cf.constraints([ic],{},doc)[0]=={"unloaded timer control stub"}
    assert not cf.constraints([ic],{"C1":("C",("osc","GND"),10000)},doc)[0]


def resistor(sig,value):
    return dict(kind="R",library="",pkg="AX",sch=value,pcb=value,ambiguous=False,
                pads={"1":(sig,[sig]),"2":("VCC",["VCC"])})


def test_address_domain_and_mask():
    fs={"devices":[("EPROM","",[(s,s) for s in ("A0","A1","A2","VCC")])],"passives":[]}
    ps={"R1":resistor("A0","1M"),"R2":resistor("A1","4.7k"),"R3":resistor("A2","4.7k")}
    w={"R1":dict(valid=True,estimate=4700,extreme=True,outside=True,interval=[1000,10000])}
    h=joint.infer(fs,ps,"R1",ps["R1"],w)
    assert h["contradiction"] and h["supported"] and h["choice"]==4700
    assert not joint.infer(fs,ps,"R1",ps["R1"],{})["supported"]
    ps["R3"]=resistor("A2","10k")
    assert not joint.infer(fs,ps,"R1",ps["R1"],w)["supported"]


def test_rejection_denominator_and_partial():
    def item(sites,good,written):
        return dict(truth=["open:R2.1","lost:R1"],C=dict(
            sites=sites,offered=True,correct=good,written=written,ok=good and written))
    r=measure([item(["open:R2.1"],False,True),item(["lost:R1","open:R2.1"],True,False)],"C")
    assert (r["located"],r["locations"],r["falseReject"],r["misrepair"],r["repaired"])==(3,4,1,1,0)


def test_published_pair_ledger():
    import json
    import recount_pair
    from pair_flow import digest
    root=Path(__file__).resolve().parent
    report=json.loads((root/"report.json").read_bytes())
    gaps=json.loads((root/"gaps.json").read_bytes())
    assert report["seal"]==gaps["seal"]
    checks=recount_pair.check(report)
    assert checks["boards"]==12
    for name,stamp in report["rules"]["files"].items():
        assert (root/name).resolve().parent==root and digest(root/name)==stamp
    reviewed={x["id"]:x for x in report["rows"] if x["group"]=="main" and x["kind"].startswith("lost")}
    assert {x["id"] for x in gaps["rows"]}==set(reviewed)
    for entry in gaps["rows"]:
        row=reviewed[entry["id"]]
        assert row["C"]["ok"]==entry["C"]["complete"]
        for k in "AB":
            item=entry[k]
            assert row[k]["previewOK"]==item["caseOK"]
            if item["caseOK"]:
                assert item["both"] and item["geometry"] and item["nominal"]


def test_site_diagnostic_does_not_relax_value():
    from publish_gaps import part
    from copy import deepcopy
    gold=fixture(("R1",))
    original=raw(gold)
    edited=deepcopy(gold)
    assert part(gold,edited,"R1")["both"]
    for key,tag in (("sch","part"),("brd","element")):
        edited[key].find(".//"+tag).set("value","9234")
    wrong=part(gold,edited,"R1")
    assert wrong["geometry"] and not wrong["nominal"] and not wrong["both"]
    edited["brd"].find(".//element").set("x","45")
    assert not part(gold,edited,"R1")["geometry"]
    assert raw(gold)==original
