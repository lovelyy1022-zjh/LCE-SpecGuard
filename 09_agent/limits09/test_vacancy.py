"""Offline retained-branch safety checks."""
from fractions import Fraction
from pathlib import Path
import json
import os
import sys
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import vacancy as v
from reblind09.test_reblind_equivalence import fixture, raw
from field09.blind import _delete


def planar(layer="1"):
    doc = fixture(("R1",))
    sch, brd = doc["sch"], doc["brd"]
    sets = sch.find(".//devicesets")
    sets.remove(sets.find("deviceset[@name='C']"))
    _delete(doc,"R1")
    sym = ET.SubElement(sch.find(".//symbols"),"symbol",name="supply")
    ET.SubElement(sym,"pin",name="GND",x="0",y="0")
    ds = ET.SubElement(sets,"deviceset",name="source",prefix="P")
    ET.SubElement(ET.SubElement(ds,"gates"),"gate",name="P",symbol="supply")
    ET.SubElement(sch.find(".//parts"),"part",name="P1",library="passives",deviceset="source")
    ET.SubElement(sch.find(".//instances"),"instance",part="P1",gate="P",x="7.54",y="2")
    s,g = sch.findall(".//segment")
    ET.SubElement(g,"pinref",part="P1",gate="P",pin="GND")
    ET.SubElement(s,"wire",x1="2.46",x2="0",y1="2",y2="2",layer="91")
    ET.SubElement(s,"label",x="0",y="2")
    live,ground = brd.findall(".//signals/signal")
    live.find("wire").attrib.update(x1="1.4",y1="7",x2="0.3",y2="7",width="0.15",layer=layer)
    ground.remove(ground.find("wire"))
    p = ET.SubElement(ground,"polygon",layer=layer,width="0.15")
    for x,y in [(0,0),(0,10),(10,10),(10,0)]:
        ET.SubElement(p,"vertex",x=str(x),y=str(y))
    return doc


@pytest.mark.parametrize("layer",["1","16"])
def test_both_layers_offer_location_but_no_write(layer):
    doc = planar(layer)
    before = raw(doc)
    row, = v.scan(before)
    hint = row["groundHypothesis"]
    assert hint["center"]==(2,7) and hint["ground"]==(2.6,7) and hint["layer"]==layer
    assert row["block"] and row["slot"] is None and v.slots(doc)==[]
    assert raw(doc)==before


@pytest.mark.parametrize("danger",["cutout","via","foreign","opposite","bend","crossing"])
def test_unverified_clearance_cannot_claim_plane(danger):
    doc = planar()
    signal,ground = doc["brd"].findall(".//signal")
    poly=ground.find("polygon")
    if danger=="cutout":
        poly.set("pour","cutout")
    elif danger=="via":
        ET.SubElement(signal,"via",x="2.6",y="7",drill=".3")
    elif danger=="foreign":
        ground.remove(poly)
        signal.append(poly)
    elif danger=="opposite":
        poly.set("layer","16")
    elif danger=="bend":
        poly.find("vertex").set("curve","90")
    elif danger=="crossing":
        ET.SubElement(signal,"wire",x1="2.5",x2="2.7",y1="6.9",y2="7.1",layer="1",width="0.1")
    assert not any(t.get("groundHypothesis") for t in v.scan(raw(doc)))
    assert not v.slots(doc)


def test_domain_and_orientation_veto():
    p = dict(kind="R",pkg="0603",pads={"1":("GND",["GND"]),"2":("DGND",["DGND"])})
    assert v.rating("R1",p,{},None,[],[])[1].startswith("veto:")
    p["pads"]["2"]=("RXD",["RXD"])
    x = dict(kind="R",ref="R1",pkg="0603",nets=["RXD","GND"],
             hints=dict(direct=True,floatingLabel=True))
    assert v.rating("R1",p,{},None,[],[x])[1].startswith("veto:")


def test_parallel_bank_needs_independent_support():
    p = dict(kind="C",pkg="0603",pads={"1":("VCC",["VCC"]),"2":("GND",["GND"])})
    x = dict(kind="C",ref="C9",pkg="0603",nets=["GND","VCC"])
    g = dict(role="decoupling",preferred=100000,basis="device_function",low=10000,high=1000000)
    fs = dict(passives=[[f"C{i}","1uF","1uF","unused","0603",["1",a,[a]],["2","GND",["GND"]]]
                     for i,a in enumerate(["VCC","VDD","VCORE"],1)],devices=[])
    alt = [(Fraction(1000000),"decoupling","network","other")]
    assert v.rating("C9",p,fs,g,[],[x])[1].startswith("veto:")
    assert v.rating("C9",p,fs,g,alt,[x])[0]==1000000
    fs["passives"][0][2]="10uF"
    assert v.rating("C9",p,fs,g,alt,[x])[0] is None


def test_old_real_project_control():
    if os.getenv("RUN_VACANCY_OLD")!="1":
        pytest.skip("opt-in previous arbiter09 archive")
    base=Path(__file__).resolve().parents[2]
    folder=base/"artifacts/arbiter09/run1"
    rows=json.loads((base/"09_agent/arbiter09/report.json").read_bytes())["rows"]
    counts=[0,0,0]
    for row in rows:
        if row["group"]!="main":
            continue
        if row["final"]["written"]:
            path=folder/"decisions"/row["id"]/"new"
        elif not row["truth"]:
            path=folder/"inbox"/row["id"]
        else:
            continue
        items=v.scan({k:(path/("board."+k)).read_bytes() for k in ("sch","brd")})
        if row["final"]["ok"]:
            assert not items
            counts[0]+=1
        elif not row["truth"]:
            assert not items
            counts[1]+=1
        elif row["missing"]:
            row,=items
            assert row["block"] and row["groundHypothesis"]["center"]==(14.1097,5.7531)
            counts[2]+=1
    assert counts==[37,36,1]
