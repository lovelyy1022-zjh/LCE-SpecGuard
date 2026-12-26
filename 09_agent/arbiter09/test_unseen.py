"""Generated, offline vacancy tests and opt-in replay of earlier public cases."""
import json
import os
from pathlib import Path
import sys
from fractions import Fraction
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import unseen
from reblind09.test_reblind_equivalence import fixture, raw
from field09.blind import _delete
from geo_rebuild import insert


def damaged():
    doc = fixture(("R1",))
    sets = doc["sch"].find(".//devicesets")
    sets.remove(sets.find("deviceset[@name='C']"))
    for i, seg in enumerate(doc["sch"].findall(".//segment")):
        ET.SubElement(seg, "wire", x1=("2.46","7.54")[i], x2=str(i*10), y1="2", y2="2", layer="91")
    for i, wire in enumerate(doc["brd"].findall(".//signal/wire")):
        wire.set("x1", ("1.4","2.6")[i])
        wire.set("x2", ("0","4.1")[i])
    _delete(doc, "R1")
    return doc


def inputs():
    p = dict(kind="R",pkg="0603",pads={"1":("VCC",["VCC"]), "2":("n",["n"])})
    slot = dict(kind="R",pkg=p["pkg"],nets=["n","VCC"],ref="R1")
    g = dict(preferred=4700,low=2200,high=10000,role="pullup",basis="device_function")
    first = [(Fraction(4700),"pullup","pin","first")]
    f = dict(devices=[["","",[("P1.3/NRST","n"),("VDD","VCC")]]])
    return p,f,g,first,slot


def test_rebind_hidden_definition_preserves_exact_segment_and_unselected_objects():
    doc = damaged()
    doc["sch"].find(".//deviceset").set("name","10KOHM")
    raw_before = raw(doc)
    choice, = unseen.slots(doc)
    assert raw_before == raw(doc) and choice["fixed"] is None
    assert choice["model"][1] == "10KOHM" and choice["part"].get("deviceset") == "10KOHM"
    assert all(link[3] in doc["sch"].findall(".//segment") for link in choice["links"])
    insert(doc,dict(choice,value="10k"))
    assert not unseen.scan(raw(doc))


def test_labelled_single_supply_pin_has_exact_physical_witness():
    doc = damaged()
    sch = doc["sch"]
    symbol = ET.SubElement(sch.find(".//symbols"),"symbol",name="supply")
    ET.SubElement(symbol,"pin",name="VCC",x="0",y="0")
    ds = ET.SubElement(sch.find(".//devicesets"),"deviceset",name="source",prefix="P")
    ET.SubElement(ET.SubElement(ds,"gates"),"gate",name="P",symbol="supply")
    ET.SubElement(sch.find(".//parts"),"part",name="P1",library="passives",deviceset="source")
    ET.SubElement(sch.find(".//instances"),"instance",part="P1",gate="P",x="2.46",y="2")
    seg = sch.find(".//segment")
    seg.remove(seg.find("wire"))
    ET.SubElement(seg,"pinref",part="P1",gate="P",pin="VCC")
    ET.SubElement(seg,"label",x="2.46",y="2")
    before = raw(doc)
    slot, = unseen.slots(doc)
    audit, = unseen.scan(before)
    assert audit["slot"] and "labelled pin at direct contact" in audit["evidence"]
    assert any(link[3] is seg for link in slot["links"]) and before == raw(doc)
    insert(doc,dict(slot,value="4.7K"))
    assert not unseen.scan(raw(doc))


def test_different_pages_never_share_endpoints():
    doc = damaged()
    pages = doc["sch"].find(".//sheets")
    nets = pages.find("sheet/nets")
    other = ET.SubElement(pages,"sheet")
    ET.SubElement(other,"instances")
    target = ET.SubElement(other,"nets")
    item = nets[-1]
    nets.remove(item)
    target.append(item)
    assert not unseen.scan(raw(doc))
    target.remove(item)
    nets.append(item)
    assert unseen.scan(raw(doc))[0]["block"]
    assert not unseen.slots(doc)


def test_unsupported_through_hole_is_a_hold_only():
    doc = damaged()
    for pad in doc["brd"].findall(".//smd"):
        pad.tag = "pad"
        pad.set("drill","0.6")
    assert not unseen.slots(doc)
    hint, = unseen.scan(raw(doc))
    assert hint["block"] and not hint["slot"]


def test_one_missing_route_cannot_be_extrapolated():
    doc = damaged()
    sig = doc["brd"].find(".//signal")
    sig.remove(sig.find("wire"))
    assert not unseen.slots(doc)
    assert unseen.scan(raw(doc))[0]["block"]


def test_masked_invariant_reject_rating_disagreement_or_missing_witness():
    p,f,g,other,s = inputs()
    run = lambda opts: unseen.rating("R1",p,f,g,other,opts)[0]
    assert run([s]) == 4700
    assert run([dict(s,model="1000000",fixed="1",value="100k")]) == 4700
    assert not run([s,s])
    assert not run([dict(s,nets=["GND","VCC"])])
    assert not unseen.rating("R1",p,f,dict(g,preferred=3300),other,[s])[0]
    assert not unseen.rating("R1",p,f,g,[(4700,"pullup","weak","first")],[s])[0]
    f["devices"]=[["","",[("NRST","n")]], ["","",[("VDD","VCC")]]]
    assert not run([s])


def test_cross_device_usb_requires_polarity_and_separate_devices():
    p,f,g,_,s = inputs()
    g.update(preferred=27,low=20,high=33,role="series")
    p["pads"]={"1":("A",["A"]),"2":("B",["B"])}
    s["nets"]=["A","B"]
    def rate(a,b):
        f["devices"]=[["","",a],["","",b]]
        return unseen.rating("R1",p,f,g,[(27,"series","pin","first")],[s])[0]
    assert rate([("USB_DP","A")],[("D+","B")]) == 27
    assert not rate([("USB_DP","A")],[("D-","B")])
    assert not rate([("USB_DM","A"),("D-","B")],[])


def test_prior_accepted_results():
    if os.environ.get("RUN_UNSEEN_OLD") != "1":
        pytest.skip("opt-in prior archived cases")
    base = Path(__file__).resolve().parents[2]
    for version, ok, lost in [("roles09",48,7),("rescan09",36,6)]:
        rows = json.loads((base/"09_agent"/version/"report.json").read_bytes())["rows"]
        root = base/"artifacts"/version/"run1"
        good = bad = clean = 0
        for row in rows:
            if row["group"] != "main":
                continue
            if row["final"]["written"]:
                path = root/"decisions"/row["id"]/"new"
            elif not row["truth"]:
                path = root/"inbox"/row["id"]
            else:
                continue
            findings = unseen.scan({k:(path/("board."+k)).read_bytes() for k in ("sch","brd")})
            if not row["truth"]:
                assert not findings
                clean += 1
            elif row["final"]["ok"]:
                assert not findings
                good += 1
            elif row["missing"]:
                assert any(x["block"] for x in findings)
                bad += 1
        assert (clean,good,bad)==(36,ok,lost)
