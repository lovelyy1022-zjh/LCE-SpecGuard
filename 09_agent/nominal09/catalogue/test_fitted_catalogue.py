"""Exact SKU, assembly conflict and replay checks. No network required."""
from collections import Counter
import json
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from catalogue import fitted


def sides(name="PARTNO",number="ERJ-3EKF3162V"):
    pair=[ET.Element("part",value="100"),ET.Element("element",value="100")]
    for e in pair:
        ET.SubElement(e,"attribute",name=name,value=number)
    return pair


@pytest.mark.parametrize("name",["PARTNO","PART_NO","P/N","PART NUMBER","PART#",
                                 "Part.Number","MFR PART NO","料号"])
def test_exact_alias(name):
    pair=sides(name)
    row=fitted.identities(pair,"R","0603")
    assert row["direct"] and row["dual"] and row["vendor"]=="PANASONIC"
    assert row["q"]==31600
    for e in pair:
        e.set("value","wrong")
    assert fitted.identities(pair,"R","0603")==row


@pytest.mark.parametrize("key,value",[
    ("MPN_2","ERJ3EKF1022V"),("ALT_PART_NO_2","ERJ3EKF1022V"),
    ("ALTERNATE_MFR_2","KEMET"),("MFR_PART#","UNRECOGNIZED"),
    ("PARTNO_2","ERJ3EKF3162V or unmatched"),("PACKAGE","R0402"),
    ("MPN","ERJ3EKF3162V-ALT"),("MFGNAME","no-name"),("DNF","Y"),
    ("PN","BOARD-INTERNAL-PN"),("DNI","1"),("DNP","yes"),
])
def test_conflict(key,value):
    pair=sides()
    ET.SubElement(pair[0],"attribute",name=key,value=value)
    assert not fitted.identities(pair,"R","0603")


def test_alternate_never_identifies():
    assert not fitted.identities(sides("ALT-PARTNO"),"R","0603")
    assert not fitted.identities(sides("PARTNO_2"),"R","0603")
    assert not fitted.identities(sides("PARTNO","unknown"),"R","0603")


def test_same_side_maker():
    pair=sides()
    pair[1].clear()
    assert not fitted.identities(pair,"R","0603")
    ET.SubElement(pair[1],"attribute",name="MF",value="Panasonic")
    assert not fitted.identities(pair,"R","0603")
    ET.SubElement(pair[0],"attribute",name="MF",value="Panasonic")
    assert fitted.identities(pair,"R","0603")["q"]==31600


def test_model_registry():
    data=json.loads((HERE/"models.json").read_bytes())
    assert len(data)==211 and len(fitted.catalog())==217
    assert len(fitted.prev.catalog().keys()&data.keys())==16
    assert Counter(row["vendor"] for row in data.values())=={
        "PANASONIC":133,"SAMSUNG":76,"TDK":2}
    for code,item in data.items():
        pair=sides(number=code)
        row=fitted.identities(pair,item["kind"],item["case"])
        assert row["q"]==item["q"] and row["voltage"]==item["voltage"]
        assert row["vendor"]==item["vendor"] and item["url"].startswith("https://")
        assert not fitted.identities(pair,"R" if item["kind"]=="C" else "C",item["case"])
    assert fitted.catalog()["CGA5L1X7S1A226M160AC"][3:]==(22000000,10)


def test_replay_summary():
    d=json.loads((HERE/"history.json").read_bytes())
    assert d["calls"]==0 and d["history"] and d["models"]==fitted.DIGEST
    assert len({r["input"] for r in d["records"]})==48
    for project,stats in d["stats"].items():
        rows=[r for r in d["records"] if r["project"]==project]
        assert stats["corrected"]==sum(r["correct"] for r in rows)
        assert stats["prior"]==sum(r["prior"] for r in rows)
        assert stats["normal"]==1 and stats["controlWrites"]==0
        assert not stats["incorrect"]
        assert all(not r["correct"] or (r["writes"]==[r["ref"]] and r["output"]) for r in rows)
    stale=d["controls"].pop("stale-both")
    assert stale==dict(tests=6,proposals=6)
    assert sum(row["tests"] for row in d["controls"].values())==124
    assert not any(row["proposals"] for row in d["controls"].values())
