"""All tests are offline and use generated XML or published counters."""
from pathlib import Path
import sys
import json
from copy import deepcopy
import xml.etree.ElementTree as ET
import random

import pytest

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from prepare_new import variants,b
from geo_rebuild import nominal,ref_for,choose,insert,read,analyze
from chain import inspection,verdict,create,release
from grade_new import verify,metrics
from reblind09.equivalence import assess
from test_reblind_equivalence import fixture,raw


def board():
    doc=fixture(("R1",))
    lib=doc["sch"].find(".//library")
    part=doc["sch"].find(".//part")
    lib.find("devicesets").remove(lib.find(".//deviceset[@name='C']"))
    part.set("deviceset","4.7KOHM")
    lib.find(".//deviceset").set("name","4.7KOHM")
    for i,seg in enumerate(doc["sch"].findall(".//segment")):
        ET.SubElement(seg,"wire",x1=str(5+(2*i-1)*2.54),y1="2",x2=str(5+(2*i-1)*9),y2="2")
    doc["brd"].findall(".//signal")[1].find("wire").set("x1","2.6")
    return doc


def test_geometry_roll_forward_without_golden_value(tmp_path):
    doc=board()
    original=raw(doc)
    b._delete(doc,"R1")
    pair=raw(doc)
    facts,parts,model=analyze(pair)
    assert not parts
    info,slot=choose(model,parts)
    # There are no other resistors from which to infer the original number.
    assert slot and slot["ref"]=="R90001" and info["evidence"]=="fixed"
    assert info["basis"]=="temporary"
    insert(model,slot)
    assert assess(original,raw(model),["lost:R1"])["equivalent"]
    state=create(pair,dict(alerts=[],rules=[dict(refs=["R2"],role="unknown",unit="ohm",min=0,max=0)]),
                 tmp_path/"stage")
    assert state["rebuilt"] and state["candidate"]
    assert assess(original,read(tmp_path/"stage"),["lost:R1"])["equivalent"]


def test_partial_does_not_authorize_invention():
    doc=board()
    b._delete(doc,"R1")
    a=doc["brd"].findall(".//signal")[0]
    a.remove(a.find("wire"))
    _,parts,model=analyze(raw(doc))
    assert choose(model,parts)[1] is None


def test_audit_no_previous_result_and_fresh_constraints():
    doc=board()
    net=doc["brd"].find(".//signal")
    net.remove(net.find("contactref"))
    req,state=inspection(raw(doc))
    messages=json.loads(req)["messages"]
    assert [x["role"] for x in messages]==["system","user"]
    assert set(json.loads(messages[1]["content"]))=={"devices","passives","spans"}
    assert state["local"]==["open:R1.1"]
    decision=verdict(state,dict(alerts=[],uncertain=False))
    assert decision["stop"] and not release(dict(candidate=True,outside=[]),decision)[0]


def test_independent_hold():
    clean=dict(local=[],unsafe=False,uncertainSlot=False)
    proposal=dict(candidate=True,outside=[])
    assert not release(proposal,verdict(clean,None))[0]
    assert not release(proposal,verdict(clean,dict(alerts=[],uncertain=True)))[0]
    ok=verdict(clean,dict(alerts=[],uncertain=False))
    assert release(proposal,ok)[0] and not release(dict(proposal,outside=["R1"]),ok)[0]
    assert not release(dict(candidate=False,reason="blocked"),None)[0]


def test_staged_cases_count():
    doc=fixture(("C1","R1","R2","R3","C2"))
    trials=list(variants(doc,b._targets(doc),random.Random(11)))
    assert len(trials)==20 and sum(g=="main" for g,*_ in trials)==16
    assert len({s[0] for g,k,t,s,_ in trials if g=="main" and k=="lost"})==4
    assert sum(k=="lost" and g=="residual" for g,k,*_ in trials)==1
    assert len({raw(t)["sch"]+raw(t)["brd"] for _,_,t,_,_ in trials})==20


def test_no_hit_credit_for_wrong_reference():
    m=metrics([dict(truth=["lost:C1"],sites=["lost:C90001"])],"sites")
    assert m["detected"]==1 and m["located"]==m["exact"]==0
    assert ref_for("R",{"R1","R3"})==("R2","interior")
    assert nominal("C","0.1UF-0603")=="0.1uF" and not nominal("R","R_0603")


def test_public_breakdown_when_available():
    f=HERE/"report.json"
    if f.exists():
        doc=json.loads(f.read_bytes())
        verify(doc)
        assert len(doc["rows"])==160
        other=deepcopy(doc)
        other["rows"][0]["bill"]="1000"
        with pytest.raises(ValueError):
            verify(other)
