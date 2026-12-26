import xml.etree.ElementTree as ET

import reason
from smoke import fixture
from bench import parse_pair,serial,remove
from recover import features,connectivity


def state(wire=False):
    return dict(phase="electrical",slots=[],issues={"unresolved-wire":None} if wire else {},
                simulation={"weak":[]},repairs={},suspects={})


def test_redundant_tap_vs_broken_span():
    wire=ET.fromstring('<wire x1="15" y1="2" x2="5" y2="2"/>')
    assert reason.on_segment((10,2),wire)
    assert not reason.on_segment((5,2),wire)
    assert not reason.on_segment((10,2.01),wire)
    doc=parse_pair(fixture())
    n=doc["brd"].find(".//signals")
    sig=ET.SubElement(n,"signal",name="extra")
    sig.append(wire)
    issues,_,notes,_=reason.classify(doc,state(True))
    assert not issues and "wire" in notes
    remove(doc,"R2")
    s=state(True)
    s["slots"]=[{"brd":(4,3)}]
    assert "unresolved-wire" in reason.classify(doc,s)[0]


def test_fixed_library_vs_unsupported_stimulus():
    doc=parse_pair(fixture())
    s=state()
    key="common:R2"
    s["issues"][key]=None
    s["suspects"]["R2"]={"role":"indicator"}
    assert not reason.classify(doc,s)[0]
    s["repairs"][key]=("both","R2","4.7k")
    assert key in reason.classify(doc,s)[0]
    s["repairs"].clear()
    s["simulation"]["weak"]=["SDA"]
    assert key in reason.classify(doc,s)[0]


def test_confirmed_product_not_just_resistor_family():
    doc=parse_pair(fixture())
    a,b,*_=connectivity(doc)
    for r in ("R1","R2","R3"):
        a[r].set("deviceset","GEN")
        ET.SubElement(b[r],"attribute",name="MPN",value="RES-1708")
    for n in (a,b):
        n["R2"].set("value","10k")
    assert list(reason.consensus(doc,features(doc)))==[("R3","10000",["R1","R2"])]
    b["R2"].find("attribute").set("value","RES-1709")
    assert not list(reason.consensus(doc,features(doc)))


def test_charge_requires_a_load_and_independent_storage(monkeypatch):
    def x(kind,value):
        return dict(kind=kind,device="generic",nodes=["VCC","GND"],value=value)
    info=dict(C1=x("C","1nF"),C2=x("C","10uF"))
    assert not list(reason.charge_flags(info))
    info["U1"]=x("","driver")
    monkeypatch.setattr(reason,"compare",lambda *a:dict(trials=[dict(value=1e-9,passed=False)]))
    assert list(reason.charge_flags(info))==["C1"]
    info["C1"]["value"]="47nF"
    assert not list(reason.charge_flags(info))


def test_limit_failure_keeps_source(tmp_path):
    doc=parse_pair(fixture())
    node=doc["brd"].find(".//signal[@name='VCC']")
    node.remove(node.find("contactref"))
    data=serial(doc)
    dest=tmp_path/"copy"
    y=reason.review(data,(),dest,limit=0)
    assert y["stop"]=="limit" and not dest.exists()
    assert serial(doc)==data
