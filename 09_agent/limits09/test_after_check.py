"""Offline checks. Do not base assertions on the live API or paid responses."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))

import after_check as checks
from logic_sweep import dividers,masked
from parameter import fits


def r(a,b,x="1k"):
    return dict(kind="R",sch=x,pcb=x,pkg="0603",ambiguous=False,pads={"1":(a,[a]),"2":(b,[b])})


def test_channel_needs_matching_devices_and_opposite_names():
    f=dict(devices=[["Q","NPN",[["B",n],["E","GND"],["C","out"+n]]] for n in ("n1","n2")]+
                   [["H","",[["1","IN_LEFT"],["2","IN_RIGHT"]]]])
    p=dict(R1=r("IN_LEFT","n1"),R2=r("n2","IN_RIGHT","47k"))
    assert list(checks.mirrored(f,p))==[("R1","R2")]
    f["devices"][0][1]="other"
    assert not list(checks.mirrored(f,p))
    f["devices"][0][1]="NPN"
    p["R1"]["pads"]["1"]=("IN_LEFT",[])
    assert not list(checks.mirrored(f,p))


def test_added_series_resistor_is_not_an_independent_peer():
    p=dict(R1=r("VCC","N$32"))
    new=dict(p,R2=r("N$32","OUT"))
    assert list(checks.series_copy(p,new))==["R2"]
    assert not list(checks.series_copy(new,new))
    assert not list(checks.series_copy(p,dict(new,R3=r("N$32","GND"))))


def test_omit_target_and_keep_nonunique_values():
    p=dict(R1=r("DIN_5V","DIN_3V3","UNKNOWN"),R2=r("DIN_3V3","GND","3.3k"))
    facts=dict(devices=[["u","",[["DIN","DIN_3V3"]]]])
    d,=dividers(facts,p)
    plan=masked(p,d,"R1")
    assert [q for q in plan["grid"] if fits(q,plan["bounds"])]==[1500,1800]
    assert masked(p,d,"R2") is None
    p["R1"].update(sch="12k",pcb="1k")
    assert masked(p,d,"R1")==plan
    assert masked(p,d,"R2") is None
    assert not list(dividers(facts,dict(p,R3=r("DIN_3V3","GND"))))
    assert not list(dividers(facts,dict(p,R1=r("OTHER_5V","DIN_3V3"))))
    assert not list(dividers(dict(devices=[]),p))
