"""Offline guard tests. Full ngspice runs are in paired.py."""
import xml.etree.ElementTree as ET
import guard
from planesense import inside, distance, solid
from smoke import fixture
from bench import parse_pair, serial, remove


def polygon():
    return ET.fromstring('<polygon layer="1"><vertex x="0" y="0"/><vertex x="10" y="0"/>'
                         '<vertex x="10" y="10"/><vertex x="0" y="10"/></polygon>')


def test_inside_and_edge_clearance():
    p=polygon()
    assert inside((5,5),p,.2)
    assert not inside((0,0),p,0)
    assert not inside((5,.1),p,.2)
    assert not inside((-2,5),p,.1)
    p[2].set("curve","20")
    assert not inside((5,5),p,.2)
    assert distance((3,4),(0,0),(0,0))==5


def test_return_rejects_conflicts():
    doc=parse_pair(fixture())
    g=doc["brd"].find(".//signal[@name='GND']")
    g.append(polygon())
    assert solid(doc,"GND",(5,5),.35)
    v=doc["brd"].find(".//signal[@name='VCC']")
    v.append(polygon())
    assert not solid(doc,"GND",(5,5),.35)
    v.remove(v[-1])
    ET.SubElement(v,"wire",layer="1",width=".3",x1="1",y1="5",x2="9",y2="5")
    assert not solid(doc,"GND",(5,5),.35)
    v.remove(v[-1])
    cut=polygon()
    cut.set("pour","cutout")
    g.append(cut)
    assert not solid(doc,"GND",(5,5),.35)


def test_gate_detects_unconnected_and_wrong_pair():
    d=parse_pair(fixture())
    d["brd"].find(".//element[@name='R1']").set("value","680")
    assert "pair:R1" in guard.residuals(serial(d),(),[])
    d=parse_pair(fixture())
    n=d["brd"].find(".//signal[@name='VCC']")
    n.remove(n.find("contactref"))
    assert any(k.startswith("pad:") for k in guard.residuals(serial(d),(),[]))


def test_requires_value_and_spice_support():
    doc=parse_pair(fixture())
    remove(doc,"R2")
    s=dict(kind="R",brd=(15,30),sch=(30,30),nets=("SDA","VCC"),package="0603",
           unused=["4.7KOHM"],test={"trials":[dict(value=4700,passed=False)]})
    assert guard.assemble(doc,s) is None
    s["test"]["trials"][0]["passed"]=True
    assert guard.assemble(doc,s)[0]=="R90001"
    assert guard.assemble(doc,dict(s,unused=["4.7KOHM","1KOHM"])) is None
    assert guard.assemble(doc,dict(s,brd=None)) is None


def test_iteration_limit_and_guard_no_publish(tmp_path,monkeypatch):
    d=parse_pair(fixture())
    d["brd"].find(".//element[@name='R1']").set("value","4700")
    data=serial(d)
    dest=tmp_path/"out"
    assert guard.review(data,(),dest,limit=0)["stop"]=="limit"
    monkeypatch.setattr(guard,"scan",lambda doc,cards: dict(issues={},repairs={}) if
        doc["brd"].find(".//element[@name='R1']").get("value")=="10000" else
        dict(issues={"value:R1":True}, repairs={"value:R1":("value","R1","10000")},phase="connectivity"))
    monkeypatch.setattr(guard,"residuals",lambda *args:["reject"])
    assert not guard.review(data,(),dest)["written"]
    assert not dest.exists() and not list(tmp_path.iterdir())
    assert data==serial(d)
