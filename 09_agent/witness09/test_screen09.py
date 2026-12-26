"""Exercise the opt-in review screen and the paired follow-up."""
import copy

from screen import evidence, norm, screen
from smoke import fixture
from bench import remove, serial, parse_pair
from audit_slices import indistinguishable
from experiment import digest


def item(kind,value,nets,device="GEN",pkg="0603"):
    return dict(kind=kind,value=value,nodes=nets,device=device,pkg=pkg)


def test_channels_and_symmetric_loads():
    assert norm("XOUT")==norm("XIN")
    info={"C1":item("C","22pF",["XIN","GND"]),"C2":item("C","22pF",["XOUT","GND"])}
    assert not evidence(info)
    info["C2"]["value"]="0.5pF"
    assert len(evidence(info))==2
    assert not evidence({"C1":item("C","10uF",["VCC","GND"]),
                         "C2":item("C","0.1uF",["VCC","GND"])})


def test_led_requires_an_unshared_node_and_declared_ground():
    info={"R2":item("R","100k",["VCC","LED_A"]),"D1":item("","",["LED_A","GND"],"LED")}
    assert "indicator current:R2" in evidence(info)
    info["U1"]=item("","",["LED_A","GND"],"BUFFER")
    assert not evidence(info)


def test_optional_screen_preserves_original_veto():
    original=fixture()
    d=parse_pair(original)
    d["brd"].find(".//element[@name='R1']").set("x","55")
    assert screen(original,serial(d))["blocks"]


def test_ambiguity_control_preserves_exact_damaged_bytes():
    d=parse_pair(fixture())
    missing=copy.deepcopy(d)
    remove(missing,"R1")
    data=serial(missing)
    key=digest(data["sch"]+data["brd"])[:20]
    assert indistinguishable(d,"R1",key,"R")
    assert not indistinguishable(d,"R1","unrelated","R")
