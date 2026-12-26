"""Small local acceptance checks with no reference file in the inspector."""
import runpy
from pathlib import Path
from inspector import inspect, nominal, electrical
from recover import serial, parse_pair

fixture = runpy.run_path(str(Path(__file__).resolve().parents[1]/"function09"/"smoke.py"))["fixture"]


def test_qualifier():
    assert nominal("R","4.7KOHM-1/10W-1%(0603)") == 4700
    assert nominal("C","10UF-POLAR") == 1e-5 or abs(nominal("C","10UF-POLAR")-1e-5) < 1e-15
    assert nominal("R","RESISTOR") is None


def test_disk_controls():
    pair = fixture()
    assert not inspect(pair, pair, ())["blocks"]
    broken = dict(pair, brd=b"<bad")
    assert inspect(pair, broken, ())["blocks"]
    d = parse_pair(pair)
    d["brd"].find(".//element").set("x","666")
    assert "collateral XML edit" in inspect(pair, serial(d), ())["blocks"]
    d = parse_pair(pair)
    d["brd"].find(".//signal/wire").set("width","1")
    assert any(x.startswith("unexplained trace") for x in inspect(pair,serial(d),())["blocks"])


def test_correction_does_not_mask_other_defect():
    original = fixture()
    doc = parse_pair(original)
    net = doc["brd"].find(".//signal")
    net.remove(net.find("contactref"))
    assert inspect(original, serial(doc), ())["blocks"]
    assert not inspect(serial(doc), original, ())["blocks"]
    damaged = {k:v.replace(b'"4.7k"',b'"330"') for k,v in serial(doc).items()}
    incomplete = {k:v.replace(b'"4.7k"',b'"330"') for k,v in original.items()}
    assert "fixed library mismatch:R2" in inspect(damaged,incomplete,())["blocks"]
    assert not inspect(damaged,original,())["blocks"]


def test_weak_evidence_stays_advisory():
    blocks, concerns = set(), set()
    electrical({"C3":dict(kind="C",device="CAP",pkg="0603",value="1nF",nodes=["GND","VCC"])},
               blocks, concerns)
    assert not blocks and concerns


def test_label_is_not_a_terminal():
    d = parse_pair(fixture())
    seg = d["sch"].find(".//nets/net/segment")
    seg.remove(seg.find("pinref"))
    import xml.etree.ElementTree as ET
    ET.SubElement(seg,"wire",x1="0",x2="1",y1="0",y2="0")
    damaged = serial(d)
    assert any("branch without pins" in s for s in inspect(damaged,damaged,())["blocks"])

def test_no_unselected_dual_value_change():
    original = fixture()
    wrong = {k:v.replace(b'"10000"',b'"330"') for k,v in original.items()}
    assert "unsupported change:R1" in inspect(original,wrong,())["blocks"]


def test_two_unchanged_matching_product_peers():
    from inspector import changed_authorized
    import xml.etree.ElementTree as ET
    old = {r:ET.Element("part",value="1k") for r in ("R1","R2","R3")}
    old["R1"].set("value","2k")
    new = dict(old,R1=ET.Element("part", value="1000"))
    elems = {r:ET.Element("element",package="0603") for r in old}
    for e in elems.values():
        ET.SubElement(e,"attribute",name="MPN",value="C123456")
    assert changed_authorized("R1",old,new,elems)
    elems["R2"].set("package","0805")
    assert not changed_authorized("R1",old,new,elems)


def test_direct_supply_needs_coincident_pin_and_copper():
    from bench import remove
    from copy import deepcopy
    import xml.etree.ElementTree as ET
    doc = parse_pair(fixture())
    sch = doc["sch"]
    lib = sch.find(".//libraries/library")
    sym = ET.SubElement(lib.find("symbols"),"symbol",name="VCC")
    ET.SubElement(sym,"pin",name="P",x="0",y="0")
    dev = ET.SubElement(lib.find("devicesets"),"deviceset",name="VCC")
    ET.SubElement(ET.SubElement(dev,"gates"),"gate",name="G",symbol="VCC")
    ET.SubElement(ET.SubElement(dev,"devices"),"device",name="")
    ET.SubElement(sch.find(".//parts"),"part",name="U$1",library="L",deviceset="VCC",device="")
    instance = ET.SubElement(sch.find(".//instances"),"instance",part="U$1",gate="G",x="25",y="30")
    seg = sch.find(".//net[@name='VCC']/segment[2]")
    for tag in ("wire","label"):
        seg.remove(seg.find(tag))
    ET.SubElement(seg,"pinref",part="U$1",gate="G",pin="P")
    before = deepcopy(doc)
    remove(before,"R2")
    assert not inspect(serial(before),serial(doc),())["blocks"]
    instance.set("x","26")
    assert any("physical support" in b for b in inspect(serial(before),serial(doc),())["blocks"])
    instance.set("x","25")
    for d in (doc, before):
        d["brd"].find(".//signal[@name='VCC']/wire[2]").set("x1","13")
    assert any("physical support" in b for b in inspect(serial(before),serial(doc),())["blocks"])
