"""Synthetic checks and opt-in post-score replay; no requests or writes."""
import json
import os
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import loose
from reblind09.test_reblind_equivalence import fixture,raw
from field09.blind import _delete


def branch():
    doc=fixture(("C1",))
    sets=doc["sch"].find(".//devicesets")
    sets.remove(sets.find("deviceset[@name='R']"))
    for i,seg in enumerate(doc["sch"].findall(".//segment")):
        ET.SubElement(seg,"wire",x1=("2.46","7.54")[i],x2=str(10*i),y1="2",y2="2",layer="91")
    doc["brd"].findall(".//signal/wire")[1].set("x1","2.6")
    _delete(doc,"C1")
    return doc


def test_an_unused_definition_alone_cannot_block():
    doc=branch()
    doc["sch"].find(".//nets").clear()
    assert not loose.inspect(raw(doc))


def test_unused_passive_connected_to_three_way_junction():
    doc=branch()
    a,b=doc["sch"].findall(".//segment")
    for y in ("0","4"):
        ET.SubElement(a,"wire",x1="2.46",x2="2.46",y1="2",y2=y,layer="91")
    ET.SubElement(a,"junction",x="2.46",y="2")
    before=raw(doc)
    assert any("unused two-terminal" in row for row in loose.inspect(before))
    assert raw(doc)==before


def test_prefix_missing_and_far_label():
    doc=branch()
    ds=doc["sch"].find(".//deviceset")
    ds.attrib.pop("prefix")
    ET.SubElement(doc["sch"].find(".//parts"),"part",name="C7",library="passives",deviceset="C")
    for sig in doc["brd"].findall(".//signal"):
        sig.clear()
    a,b=doc["sch"].findall(".//segment")
    ET.SubElement(b,"label",x="10",y="2")
    assert loose.inspect(raw(doc))==["detached branch at embedded symbol spacing"]
    ET.SubElement(a,"label",x="0",y="2")
    assert not loose.inspect(raw(doc))


def test_cross_sheet_points_do_not_combine():
    doc=branch()
    doc["brd"].find(".//signals").clear()
    sheets=doc["sch"].find(".//sheets")
    nodes=sheets.find("sheet/nets")
    item=nodes[-1]
    nodes.remove(item)
    second=ET.SubElement(sheets,"sheet")
    ET.SubElement(second,"instances")
    ET.SubElement(second,"nets").append(item)
    assert not loose.inspect(raw(doc))


def test_pinless_on_both_views():
    doc=branch()
    assert any("without contacts" in row for row in loose.inspect(raw(doc)))
    for sig in doc["brd"].findall(".//signal"):
        sig.remove(sig.find("wire"))
    assert not any("without contacts" in row for row in loose.inspect(raw(doc)))


def test_opt_in_posthoc():
    if os.getenv("RUN_LOOSE_ARCHIVE")!="1":
        pytest.skip("opt-in post-score development replay")
    here=Path(__file__).resolve().parent
    run=here.parents[1]/"artifacts/limits09/run1"
    rows=json.loads((run/"results.json").read_bytes())["rows"]
    caught=missed=right=clean=escaped=0
    for row in rows:
        key=row["id"]
        if row["candidate"]["written"]:
            path=run/"revised"/key/"updated"/"candidate"
        elif not row["truth"]:
            path=run/"inbox"/key
        else:
            continue
        findings=loose.inspect({k:(path/("board."+k)).read_bytes() for k in ("sch","brd")})
        if not row["truth"]:
            clean+=1
            assert not findings
        elif row["candidate"]["ok"]:
            right+=1
            assert not findings
        elif findings:
            caught+=1
            assert row["missing"] and row["final"]["written"]
        else:
            missed+=1
            escaped+=row["final"]["written"]
    assert (caught,missed,right,clean,escaped)==(9,8,50,48,2)
