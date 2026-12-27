"""Synthetic EAGLE tests. No previous or current evaluation pairs are opened."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import landing_single as landing
from field09.blind import _delete
from intentpair09.test_thru import board
from loop09.test_devices import usb_document
from reblind09.equivalence import equivalent
from reblind09.test_reblind_equivalence import fixture, raw


def _removed(doc):
    _delete(doc, "R1")
    return raw(doc)


def _trial(si, ref="R1"):
    return dict(trials=[dict(missing=True, ref=ref, votes=[
        dict(si=si, evidence=["estimate", "first", "role"])])])


def _indicator():
    doc = usb_document()
    sch, brd = doc["sch"], doc["brd"]
    for root in (sch, brd):
        for obj in root.iter():
            for key in ("name", "symbol", "package", "deviceset", "pin"):
                v = obj.get(key)
                if v in ("RP2040", "USB_DP", "USB_DM", "aux0", "down"):
                    obj.set(key, {"RP2040":"LED", "USB_DP":"K", "USB_DM":"A",
                                  "aux0":"+5V", "down":"GND"}[v])
    sch.find(".//part").set("value", "330")
    brd.find(".//element").set("value", "330")
    ground = brd.find(".//signal[@name='GND']")
    ground.remove(ground.find("wire"))
    plane = ET.SubElement(ground, "polygon", layer="1", width="0.2")
    for x, y in [(1,5), (6,5), (6,9), (1,9)]:
        ET.SubElement(plane, "vertex", x=str(x), y=str(y))
    # Remote arc should not exclude all return projections.
    ET.SubElement(brd.find(".//signal[@name='+5V']"), "wire", x1="11", y1="3",
                  x2="12", y2="4", layer="1", width=".2", curve="90")
    return doc


def _others(doc):
    # A disjoint two-resistor branch. Neither survivor has its geometry
    # or value used as the template for the missing passive.
    extra = fixture(("R2", "R3"))
    for root in extra.values():
        for child in root.iter():
            if child.get("name") in ("VCC", "GND"):
                child.set("name", "extra"+child.get("name"))
            for k in ("y", "y1", "y2"):
                if k in child.attrib:
                    child.set(k, str(float(child.get(k))+20))
    for k, nodes in (("sch", ("parts", "instances", "nets")), ("brd", ("elements", "signals"))):
        for node in nodes:
            doc[k].find(".//"+node).extend(extra[k].find(".//"+node))
    return doc


def test_prescribed_nominal_and_competing_masked_vote():
    doc = usb_document()
    gold = raw(doc)
    assert landing.propose(gold, {})[0] is None
    damaged = _removed(doc)
    saved = deepcopy(damaged)
    edited, info = landing.propose(damaged, {})
    assert info["q"] == 27 and info["unique"] and info["claim"] == "lost:R1"
    assert equivalent(gold, edited, ["lost:R1"])
    assert landing.valid(damaged, edited, ["lost:"+info["ref"]])
    assert not landing.valid(damaged, edited, ["lost:R1"])
    assert landing.propose(edited, {})[0] is None
    assert damaged == saved
    other, conflict = landing.propose(damaged, _trial(2700))
    assert other == edited and not conflict["unique"]
    assert "RP2040" not in json.dumps(info, allow_nan=False)


def test_shared_node_and_matched_bend_only_for_preview():
    doc = usb_document()
    seg = doc["sch"].findall(".//segment")[1]
    for y in ("4", "6"):
        ET.SubElement(seg, "wire", x1="7.54", x2="7.54", y1="2", y2=y, layer="91")
    ET.SubElement(seg, "junction", x="7.54", y="2")
    sig = doc["brd"].findall(".//signal")[1]
    ET.SubElement(sig, "wire", x1="2.6", x2="2.6", y1="7", y2="6", layer="1")
    before = _removed(doc)
    edited, info = landing.propose(before, {})
    assert edited and not info["unique"] and info["freeEnds"] == 1 and info["sharedJunction"]
    assert landing.valid(before, edited, ["lost:"+info["ref"]])
    ET.SubElement(sig, "via", x="2.61", y="7", drill=".5")
    assert landing.propose(raw(doc), {})[0] is None


@pytest.mark.parametrize("fault", ["common", "value"])
@pytest.mark.parametrize("factory", [usb_document, _indicator])
def test_triple_roundtrip_and_rollback(tmp_path, fault, factory):
    doc = _others(factory())
    gold = raw(doc)
    _removed(doc)
    opened = doc["brd"].find(".//signal[@name='extraVCC']")
    opened.remove(opened.find("contactref[@element='R2']"))
    doc["brd"].find(".//element[@name='R3']").set("value", "470k")
    if fault == "common":
        doc["sch"].find(".//part[@name='R3']").set("value", "470k")
    before = raw(doc)
    saved = before.copy()
    prefix = {"open:R2.1":"extraVCC", fault+":R3":"4.7K"}
    state = landing.gate.assemble(doc, prefix, None)
    assert landing.valid(before, state, list(prefix))
    edited, info = landing.propose(state, {})
    assert edited and landing.valid(state, edited, ["lost:"+info["ref"]])
    ops = [*prefix, "lost:"+info["ref"]]
    reread = landing.gate.snapshot(tmp_path/"preview", edited)
    assert landing.valid(before, reread, ops)
    assert equivalent(gold, reread, [*prefix, "lost:R1"])
    assert not landing.valid(before, reread, ops[1:])
    assert not landing.valid(before, reread, ops+ops[-1:])
    brd = ET.fromstring(reread["brd"])
    brd.find(".//element[@name='U1']").set("x", "8")
    assert not landing.valid(before, dict(reread, brd=ET.tostring(brd)), ops)
    assert landing.gate.snapshot(tmp_path/"rollback", before) == saved


def test_projection_never_authorizes_or_discloses_labels():
    doc = _indicator()
    gold = raw(doc)
    before = _removed(doc)
    edited, info = landing.propose(before, {})
    assert info["q"] == 330 and info["candidateCount"] == 3
    assert info["returnOutline"] and not info["unique"] and info["inverse"]
    assert equivalent(gold, edited, ["lost:R1"])
    assert not any(v in json.dumps(info, allow_nan=False) for v in ("GND", "LED", "7.54", "passives"))
    # The original direct-only validator rejects the pad without a route.
    assert not landing.coupled.valid(before, edited, ["lost:"+info["ref"]])
    brd = ET.fromstring(edited["brd"])
    brd.find(".//element[@name='%s']" % info["ref"]).set("x", "2.01")
    assert not landing.valid(before, dict(edited, brd=ET.tostring(brd)), ["lost:"+info["ref"]])


@pytest.mark.parametrize("conflict", ["cutout", "nearby arc", "foreign copper", "other face", "via"])
def test_return_needs_an_uncontested_same_side_window(conflict):
    doc = _indicator()
    shape = doc["brd"].find(".//signal/polygon")
    other = doc["brd"].find(".//signal[@name='+5V']")
    if conflict == "cutout":
        shape.set("pour", "cutout")
    if conflict == "nearby arc":
        other.find("wire").attrib.update(x1="2", y1="7.1", x2="3", y2="7.1")
    if conflict == "foreign copper":
        other.append(deepcopy(shape))
    if conflict == "other face":
        shape.set("layer", "16")
    if conflict == "via":
        ET.SubElement(other, "via", x="2.55", y="7", drill=".5")
    assert landing.propose(_removed(doc), {})[0] is None


def test_no_repair_for_open_contact_or_two_possible_footprints():
    doc = usb_document()
    sig = doc["brd"].find(".//signal")
    sig.remove(sig.find("contactref[@element='R1']"))
    assert landing.propose(raw(doc), _trial(27))[0] is None
    doc = usb_document()
    for sig in doc["brd"].findall(".//signal")[:2]:
        wire = deepcopy(sig.find("wire"))
        wire.attrib.update(y1="30", y2="30")
        sig.append(wire)
    edited, info = landing.propose(_removed(doc), _trial(27))
    assert edited is None and info["reason"] == "ambiguous geometry"


def test_sense_hypotheses_need_both_pins_and_the_supply():
    slot = dict(kind="R", nets=("p", "n"))
    pins = [("SENSE+", "p"), ("SENSE-", "n"), ("VDD", "p")]
    facts = dict(devices=[("LTC4150", "", pins)])
    row, = landing._assumptions(facts, {}, slot)
    assert row == ("current sense", (.05, .1, .025))
    pins.pop()
    assert not list(landing._assumptions(facts, {}, slot))


def test_drilled_case_and_estimate_scope():
    doc = board()
    before = _removed(doc)
    assert landing.propose(before, _trial(4700, "R7"))[0] is None
    edited, info = landing.propose(before, _trial(4700))
    assert edited and info["drilled"] and info["q"] == 4700 and not info["unique"]
    assert landing.valid(before, edited, ["lost:"+info["ref"]])


def test_capacitor_si_conversion_and_public_hypothesis_units():
    slot = dict(ref="C1", kind="C", basis="first", nets=("v", "GND"), pkg="0603")
    facts = dict(devices=[("processor", "", [("VCC", "v"), ("GND", "GND"), ("IO", "a")])])
    prior = _trial(1e-6, "C1")
    q, reason, options, hard = landing._domain(facts, {}, slot, prior)
    assert reason == "supply bypass" and q == 1000000 and not hard and len(options) == 3
    assert not landing._votes(slot, _trial(float("nan"), "C1"))
    assert not landing._votes(slot, _trial(-1e-7, "C1"))
    assert not landing._votes(slot, _trial(1e-7, "C2"))


def test_matched_clamps_are_needed_for_low_speed_bias_hypothesis():
    from loop09.test_devices import passive
    devices = [
        ("USB", "", [("VBUS", "+5V"), ("D+", "p"), ("D-", "n"), ("GND", "GND")]),
        ("ATTINY", "", [("VCC", "+5V"), ("GND", "GND"), ("PB0", "a"), ("PB1", "b")]),
        ("ZENER", "", [("A", "GND"), ("K", "p")]),
        ("ZENER", "", [("A", "GND"), ("K", "n")])]
    parts = {"R1":passive("p","a","68"), "R2":passive("n","b","68")}
    pair = {"+5V","n"}
    assert landing._soft_usb(devices, parts, pair)
    assert not landing._soft_usb(devices[:-1], parts, pair)
    assert not landing._soft_usb(devices, parts, {"+5V","p"})
    parts["R2"] = passive("n","b","82")
    assert not landing._soft_usb(devices, parts, pair)
