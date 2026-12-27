"""Generated EAGLE controls only. No live model, source files or evaluation cases."""
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import order_release as order
import joint_release as joint
from oneside09.test_one_proof import attach, items, raw, schematic, translator


# Manufacturer, target, nominal (ohms or pF), code, conflicting code, test marks.
SPECS = [
    ("Yageo", "R1", 10000, "RC0603FR-0710KL", "RC0603FR-071KL", ("220", "10k", "1M")),
    ("UNIROYAL", "R1", 10000, "0805W8F1002T5E", "0805W8F1001T5E", ("220", "10k", "1M")),
    ("FENGHUA", "C1", 100000, "0805B104K500NT", "0805B103K500NT", ("1n", "100n", "10u")),
]

def as_0805(doc):
    for tree in doc.values():
        for e in tree.iter():
            for key in ("name","package"):
                if e.get(key)=="0603":
                    e.set(key,"0805")
    for side,x in zip(doc["brd"].findall(".//package[@name='0805']/smd"),("-0.9","0.9")):
        side.attrib.update(x=x,dx="0.9",dy="1.2")
    return doc


def prepare(spec, side, value, problem=None):
    vendor, ref, _, code, wrong, _ = spec
    if ref.startswith("C"):
        doc = schematic({"C1":(value,"100n","GND","+3V3"),
                         "C2":("10u","10u","GND","+3V3")}, [])
    else:
        doc = translator()
    if vendor != "Yageo":
        as_0805(doc)
    pair = items(doc,ref)
    for node in pair:
        node.set("value",value)
    if problem == "no selector":
        pair[0].attrib.pop("technology")
    if problem == "no evidence":
        return doc
    attach(pair[side], wrong if problem == "wrong code" else code,
           "Wrong company" if problem=="wrong maker" else vendor)
    if problem in ("no maker","no code"):
        field = "Manufacturer" if problem=="no maker" else "Manufacturer Part Number"
        pair[side].remove(pair[side].find("attribute[@name='%s']"%field))
    return doc


def arrange(doc, index):
    # Permute the declaration order only. No electrical or geometric changes.
    for tree in doc.values():
        for group in tree.iter():
            if group.tag not in {"parts","elements","instances","signals","nets","segment",
                                 "signal","part","element","symbols","devicesets"}:
                continue
            if index == 1:
                group[:] = list(reversed(group))
            if index == 2:
                group[:] = list(group[1:])+list(group[:1])


def solve(before,folder,prefix=None):
    prior = {"wide":{}, "trials":[]}
    prefix = prefix or {}
    state = joint.gate.assemble(joint.analyze(before)[2],prefix,None) if prefix else before
    proof,cards = order.establish(state,prior,list(prefix))
    output = joint.extend(before,state,list(prefix),prior,folder,proof,cards)
    return proof,cards,output


@pytest.mark.parametrize("spec", SPECS, ids=["yageo","uniroyal","fenghua"])
@pytest.mark.parametrize("side", [0,1], ids=["sch","pcb"])
@pytest.mark.parametrize("index", [0,1,2], ids=["original","reverse","rotate"])
@pytest.mark.parametrize("mark", [0,1,2], ids=["low","unchanged","high"])
def test_order_controls(spec,side,index,mark,tmp_path):
    vendor,ref,q,_,_,marks = spec
    doc = prepare(spec,side,marks[mark])
    arrange(doc,index)
    before = raw(doc)
    old = order.selective.prove(before,{"trials":[],"wide":{}},[])
    if vendor != "Yageo":
        # These two synthetic families exercise a genuine incremental path.
        assert not old[ref]["unique"] and not old[ref]["conflict"]
    proof,cards,result = solve(before,tmp_path)
    assert cards[ref]["side"] == ("sch","pcb")[side] and cards[ref]["clearance"]
    assert proof[ref]["reason"] == "ordered nominal" and proof[ref]["q"] == q
    assert proof[ref]["unique"] and proof[ref]["conflict"] == (mark!=1)
    after,ops,steps,fresh,_,_,checked = result
    assert before == raw(doc)
    assert checked[ref]["clearance"] and not checked[ref]["discrepancy"]
    assert fresh[ref]["unique"] and fresh[ref]["q"] == q and not fresh[ref]["conflict"]
    if mark == 1:
        assert not ops and not steps and after == before
        assert not list(tmp_path.iterdir())
        return
    assert ops == ["common:"+ref] and len(steps)==1
    assert steps[0]["accepted"] and steps[0]["cause"] == "verified order"
    assert all(before[k] != after[k] for k in ("sch","brd"))
    assert joint.read(tmp_path/"extra-0") == after and joint.verified(before,after,ops)
    part = joint.analyze(after)[1][ref]
    assert all(joint.dl.rated(part[side], ref[0])[0] == q for side in ("sch","pcb"))
    # The very same transaction must fail after an unselected element is moved.
    brd = ET.fromstring(after["brd"])
    brd.find(".//element[@name='%s2']"%ref[0]).set("x","9.5")
    assert not joint.verified(before,dict(after,brd=ET.tostring(brd)),ops)


@pytest.mark.parametrize("spec", SPECS, ids=["yageo","uniroyal","fenghua"])
@pytest.mark.parametrize("side", [0,1], ids=["sch","pcb"])
@pytest.mark.parametrize("problem", ["no evidence","no maker","no code","no selector",
                                     "wrong maker","wrong code"])
def test_missing_or_conflicting_material_refuses_write(spec,side,problem,tmp_path):
    _,ref,_,_,_,marks = spec
    doc = prepare(spec,side,marks[0],problem)
    before = raw(doc)
    proof,cards,result = solve(before,tmp_path)
    assert not cards.get(ref,{}).get("clearance")
    assert not proof[ref]["unique"] and not proof[ref]["conflict"]
    after,ops,steps,*_ = result
    assert before == after == raw(doc) and not steps and not ops and not list(tmp_path.iterdir())


@pytest.mark.parametrize("order_index", [0,1,2])
def test_order_correction_composes_with_open_and_value_prefixes(order_index,tmp_path):
    # The target has a one-sided order. Two unrelated branches already need
    # a restored contact and a board value correction. Leave R2 untouched.
    doc = schematic({"R1":("1M","10K","VIN","CLK"), "R2":("10k","10K","VIN","DATA"),
                     "R3":("3k3","3K3","extra","return"), "R4":("1k","1K","extra","return")},
                    [("TXS0102","",dict(A1="CLK",A2="DATA",B1="K2",B2="D2",
                                        VA="VIN",VB="VOUT",GND="GND"))])
    as_0805(doc)
    attach(items(doc)[1],"0805W8F1002T5E","UNIROYAL")
    signal = doc["brd"].find(".//signal[@name='extra']")
    signal.remove(signal.find("contactref[@element='R3']"))
    items(doc,"R4")[1].set("value","1M")
    arrange(doc,order_index)
    before=raw(doc)
    prefix=[("open:R3.1","extra"),("value:R4","1k")]
    if order_index==1:
        prefix.reverse()
    proof,cards,result=solve(before,tmp_path,dict(prefix))
    assert cards["R1"]["clearance"] and proof["R1"]["conflict"]
    after,ops,steps,fresh,*_=result
    assert ops==[*(s for s,_ in prefix),"common:R1"]
    assert len(steps)==1 and steps[0]["accepted"] and not fresh["R1"]["conflict"]
    assert joint.verified(before,after,ops) and not joint.verified(before,after,ops[1:])
    assert joint.read(tmp_path/"extra-0")==after
    parts=joint.analyze(after)[1]
    assert joint.dl.value(parts["R1"])==10000 and joint.dl.value(parts["R4"])==1000
    assert joint.dl.joined(parts["R3"]) and parts["R2"]==joint.analyze(before)[1]["R2"]
    assert raw(doc)==before
