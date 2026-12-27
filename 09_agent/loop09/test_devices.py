"""Offline synthetic EAGLE and pin-graph checks. No archived cases required."""
import json
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import device_limits as dl
import rebuild
from reblind09.test_reblind_equivalence import fixture, raw
from field09.blind import _delete


def passive(a, b, v, kind="R"):
    return dict(kind=kind, ambiguous=False, sch=v, pcb=v, pads={"1":(a,[a]), "2":(b,[b])})


def chip(name, **pins):
    return name, "", list(pins.items())


def usb_document():
    doc = fixture(("R1",))
    sch, brd = doc["sch"], doc["brd"]
    for el in (sch.find(".//part"), brd.find(".//element")):
        el.set("value", "27")
    sets = sch.find(".//devicesets")
    sets.remove(sets.find("deviceset[@name='C']"))
    for i, name in enumerate(("up", "down")):
        net, sig = sch.findall(".//net")[i], brd.findall(".//signal")[i]
        for node in net, sig:
            node.set("name", name)
        ET.SubElement(net.find("segment"), "wire", x1=("2.46","7.54")[i], x2=str(i*10),
                      y1="2", y2="2", layer="91")
        wire = sig.find("wire")
        wire.set("x1", ("1.4", "2.6")[i])
        wire.set("x2", ("0", "4.1")[i])
    for i, (ds, ref, pins) in enumerate((("RP2040", "U1", ("USB_DP", "USB_DM")),
                                         ("USB_MICRO", "J1", ("D+", "D-")))):
        symbol = ET.SubElement(sch.find(".//symbols"), "symbol", name=ds)
        model = ET.SubElement(sets, "deviceset", name=ds, prefix=ref[0])
        ET.SubElement(ET.SubElement(model, "gates"), "gate", name="G", symbol=ds)
        dev = ET.SubElement(ET.SubElement(model, "devices"), "device", name="", package=ds)
        con = ET.SubElement(dev, "connects")
        pkg = ET.SubElement(brd.find(".//packages"), "package", name=ds)
        ET.SubElement(sch.find(".//parts"), "part", name=ref, library="passives",
                      deviceset=ds, device="")
        ET.SubElement(sch.find(".//instances"), "instance", part=ref, gate="G", x=str(10*i), y="2")
        ET.SubElement(brd.find(".//elements"), "element", name=ref, library="passives",
                      package=ds, x=("0","4.1")[i], y="7")
        n = ET.SubElement(sch.find(".//nets"), "net", name="aux"+str(i))
        ET.SubElement(n, "segment")
        ET.SubElement(brd.find(".//signals"), "signal", name=n.get("name"))
        for j, pin in enumerate(pins):
            pad = str(j+1)
            ET.SubElement(symbol, "pin", name=pin, x="0", y=str(j*3), direction="io")
            ET.SubElement(pkg, "smd", name=pad, x="0", y=str(j*3), dx="0.5", dy="0.5", layer="1")
            ET.SubElement(con, "connect", gate="G", pin=pin, pad=pad)
            ET.SubElement(sch.findall(".//segment")[i+j*2], "pinref", part=ref, gate="G", pin=pin)
            ET.SubElement(brd.findall(".//signal")[i+j*2], "contactref", element=ref, pad=pad)
    return doc


def test_existing_usb_eagle_and_open_pad():
    doc = usb_document()
    original = raw(doc)
    row, = dl.scan(original)
    assert row["supported"] and row["nominal"] == 27 and not row["violation"]
    for el in (doc["sch"].find(".//part"), doc["brd"].find(".//element")):
        el.set("value", "2700")
    row, = dl.scan(raw(doc))
    assert row["violation"] and row["supported"]
    assert not any(s in json.dumps(row) for s in ("up\"", "down\"", "passives"))
    signal = doc["brd"].find(".//signal")
    signal.remove(signal.find("contactref[@element='U1']"))
    assert not dl.scan(raw(doc))


def test_untemplated_usb_uses_original_geometry_without_touching_others():
    doc = usb_document()
    _delete(doc, "R1")
    damaged = raw(doc)
    before = damaged.copy()
    edited, result = rebuild.propose(damaged)
    assert edited, result
    assert result["ref"].startswith("R9") and result["nominal"] == 27
    assert result["supported"] and result["inverse"] and result["delta"]
    assert before == damaged and not dl.scan(edited)[0]["violation"]
    assert rebuild.propose(edited)[0] is None


def test_no_usb_shortcuts():
    chips = [chip("RP2040", USB_DP="a", USB_DM="b"), ("USB-C", "", [("D+", "c"), ("D-", "d")])]
    assert not dl.rules(dict(devices=chips), {}, "R1", "R", ("a", "d"), 27)
    assert not dl.rules(dict(devices=chips), {"R2":passive("a","b","10")}, "R1", "R", ("a","c"), 27)
    chips[0] = chip("RP2350", USB_DP="a", USB_DM="b")
    assert not dl.rules(dict(devices=chips), {}, "R1", "R", ("a", "c"), 27)


def test_i2c_load_and_low_level_without_a_unique_nominal():
    devices = [chip("sensor", SDA="n", SCL="ck")]
    facts = dict(devices=devices)
    row, = dl.rules(facts, {"R4":passive("ck","+3V3","4.7k")}, "R2","R",("n","+3V3"),4700)
    assert row["maxLoadPF"]["fast"] == pytest.approx(75.33, abs=.02)
    assert row["lowOhms"] == pytest.approx(966.667)
    assert row["hypothesis"] == 4700 and not row["supported"] and "nominal" not in row
    low, = dl.rules(facts, {}, "R2","R",("n","+3V3"),470)
    assert low["conditional"] and not low["violation"]
    assert not dl.rules(facts, {}, "R2","R",("n","VCC"),470)


def test_xtal_and_output_bank_report_conditions():
    chips = [chip("MCU", XTAL1="a", XTAL2="b"), chip("CRYSTAL", P="a", Q="b")]
    row, = dl.rules(dict(devices=chips), {"C1":passive("GND","a","30pF","C")},
                    "C9","C",("b","GND"),15)
    assert row["seriesPF"] == 10 and row["strayPF"] is None and not row["supported"]
    chips = [chip("TLV70033", GND="GND", OUT="v")]
    row, = dl.rules(dict(devices=chips), {"C1":passive("GND","v","90nF","C")},
                    "C9","C",("v","GND"),20000)
    assert row["totalPF"] == 110000 and not row["conditional"] and not row["supported"]


def test_cc_and_usb_regulator_are_conditional():
    facts = dict(devices=[chip("USB-C", CC1="c1", CC2="c2")])
    peer = {"R9":passive("c1","GND","5.1k")}
    row, = dl.rules(facts, peer,"R3","R",("c2","GND"),51000)
    assert row["conditional"] and not row["violation"] and row["recommendation"] == 5100
    facts["devices"].append(chip("controller", CC="c2"))
    assert not dl.rules(facts, peer,"R3","R",("c2","GND"),51000)
    for model, pin, nom in (("PIC18F2550","VUSB",220000), ("FT232RL","3V3OUT",100000)):
        f = dict(devices=[chip(model, GND="GND", **{pin:"v"})])
        row, = dl.rules(f, {}, "C2","C",("v","GND"),nom)
        assert row["recommendation"] == nom and not row["violation"] and not row["supported"]
        f["devices"].append(chip("reg",OUT="v"))
        assert not dl.rules(f, {}, "C2","C",("v","GND"),nom)


def test_led_polarity_and_operating_point_only():
    facts = dict(devices=[chip("WP7113ID", A="n", K="GND")])
    row, = dl.rules(facts, {}, "R3", "R", ("+3V3","n"), 140)
    assert row["marginTypicalV"] == 0 and row["marginHighVfV"] == -.4
    assert not row["violation"] and not row["supported"]
    assert not dl.rules(facts, {}, "R3", "R", ("+3V3","n"))
    assert not dl.rules(facts, {}, "R3", "R", ("GND","n"), 140)


def test_boost_rc_requires_inductor_and_rectifier():
    chips = [chip("ATTINY43U", VBAT="v", GND="GND", VCC="o", LSW="s"),
             ("inductor","15uH",[("1","s"),("2","in")]), chip("schottky", A="s", K="o")]
    p = {"R6":passive("in","v","1k")}
    row, = dl.rules(dict(devices=chips), p,"C9","C",("v","GND"),100000)
    assert row["cutoffHz"] == pytest.approx(1591.55)
    assert not row["supported"] and row["recommendation"] == 100000
    chips[-1] = chip("schottky", A="o", K="s")
    assert not dl.rules(dict(devices=chips), p,"C9","C",("v","GND"),100000)
