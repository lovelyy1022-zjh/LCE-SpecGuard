"""Generated examples plus an opt-in replay of previously graded releases."""
from collections import Counter
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import untouched as u
from reblind09.test_reblind_equivalence import fixture, raw
from field09.blind import _delete
from branch_inputs import read


def passive(a,b,v,k="R"):
    return dict(kind=k,sch=v,pcb=v,library=k,pkg="0603",ambiguous=False,
                pads={"1":(a,[a]),"2":(b,[b])})


def indicator():
    data=dict(devices=[("LED","",[("A","lamp"),("K","GND")]),
                       ("ATTINY45","",[("PB2/SCK","secret"),("VCC","5V"),("GND","GND")])])
    parts={"R82":passive("secret","lamp","100")}
    prior={"R82":dict(valid=True,role="led",interval=[330,4700],estimate=1000,
                      outside=True,extreme=True,suspect=False)}
    return data,parts,prior


def test_drive_requires_independent_witness_and_correct_polarity():
    facts,parts,prior=indicator()
    alarm,=u._values(facts,parts,set(parts),prior)
    assert alarm["site"]=="common:R82" and alarm["block"]
    assert alarm["evidence"]["breakEvenVf"]==3.3 and "secret" not in json.dumps(alarm)
    assert not list(u._values(facts,parts,set(parts),{}))
    assert not list(u._values(facts,parts,set(parts),{"R82":{"interval":None}}))
    facts["devices"][0][2].reverse()
    facts["devices"][0][2][0]=("K","lamp")
    assert not list(u._values(facts,parts,set(parts),prior))


def test_skip_edited_branch_and_preserve_inputs(monkeypatch):
    facts,parts,prior=indicator()
    source=deepcopy(parts)
    source["R82"]["sch"]="1k"
    old,new={"sch":b"a"},{"sch":b"b"}
    monkeypatch.setattr(u,"analyze",lambda pair:(facts,source if pair==old else parts,None))
    monkeypatch.setattr(u.dl,"disputed",lambda _:set())
    monkeypatch.setattr(u,"_gaps",lambda *_:[])
    monkeypatch.setattr(u,"_roles",lambda *_:[])
    frozen=deepcopy((old,new,prior,parts,source))
    assert u.inspect(old,new,prior)==dict(scanned=0,alerts=[])
    assert u.inspect(new,new,prior)["scanned"]==1
    assert (old,new,prior,parts,source)==frozen


def test_trigger_distinguishes_timing_resistor_and_disallows_weak_prior():
    chip=("NE555","",[("TRIG","t"),("DISCH","x"),("THRES","x"),("VCC","v"),("GND","GND")])
    bjt=("NPN","",[("C","t"),("B","b"),("E","GND")])
    f=dict(devices=[chip,bjt])
    p=dict(R1=passive("v","t","470k"),R2=passive("v","x","1M"),
           R3=passive("b","s","10k"),C1=passive("x","GND","1uF","C"))
    wide=dict(valid=True,interval=[4700,100000],estimate=10000,outside=True,extreme=True,suspect=True)
    alert,=u._values(f,p,set(p),{"R1":wide,"R2":wide})
    assert alert["site"]=="common:R1" and alert["block"]
    assert alert["evidence"]["riseToThirdUs"]==pytest.approx(19.0569)
    wide["suspect"]=False
    warning,=u._values(f,p,set(p),{"R1":wide})
    assert not warning["block"]
    del p["C1"]
    assert not list(u._values(f,p,set(p),{"R1":wide}))


def test_same_bank_requires_two_untouched_witnesses():
    ports=[("A0","a"),("A1","b"),("A2","c"),("VCC","v"),("SDA","d"),("SCL","k")]
    f=dict(devices=[("EEPROM","",ports)])
    p=dict(R1=passive("v","a","56k"),R2=passive("v","b","5.6k"),R3=passive("v","c","5.6k"))
    w={"R1":dict(valid=True,interval=[2200,10000],estimate=4700,
                  outside=True,extreme=True,suspect=True)}
    alert,=u._values(f,p,set(p),w)
    assert alert["block"] and alert["evidence"]["peers"]==2
    assert not list(u._values(f,p,{"R1","R2"},w))


def shared():
    doc=fixture(("R7",))
    sets=doc["sch"].find(".//devicesets")
    sets.remove(sets.find("deviceset[@name='C']"))
    for i,seg in enumerate(doc["sch"].findall(".//segment")):
        ET.SubElement(seg,"wire",x1=("2.46","7.54")[i],x2=str(i*10),y1="2",y2="2",layer="91")
    ET.SubElement(seg,"wire",x1="7.54",x2="7.54",y1="2",y2="5",layer="91")
    ET.SubElement(seg,"junction",x="7.54",y="2")
    for i,wire in enumerate(doc["brd"].findall(".//signal/wire")):
        wire.set("x1", ("1.4","2.6")[i])
        wire.set("x2", ("0","4.1")[i])
    ET.SubElement(doc["brd"].findall(".//signal")[1],"wire",x1="2.6",x2="2.6",y1="7",y2="8",layer="1")
    return doc


def test_shared_node_needs_independent_copper_and_no_public_net_names():
    doc=shared()
    original=raw(doc)
    assert not u.inspect(original,original)["alerts"]
    _delete(doc,"R7")
    before=raw(doc)
    result=u.inspect(before,before)
    alert,=result["alerts"]
    assert alert["site"]=="" and alert["block"] and alert["evidence"]["sharedJunction"]
    assert "GND" not in json.dumps(result) and "VCC" not in json.dumps(result)
    assert raw(doc)==before
    doc["brd"].find(".//signal/wire").set("layer","16")
    assert not u.inspect(raw(doc),raw(doc))["alerts"]


def test_trace_inside_a_via_is_not_a_free_pad():
    doc=shared()
    _delete(doc,"R7")
    ET.SubElement(doc["brd"].find(".//signal"),"via",x="1.49",y="7",drill="0.35")
    assert not u.inspect(raw(doc),raw(doc))["alerts"]


def test_bus_needs_both_an_unpaired_pullup_and_a_drilled_match(monkeypatch):
    f={"devices":[("sensor","",[("SDA","d"),("SCL","k")])]}
    p={"R1":passive("k","3V3","4.7k")}
    slot=dict(kind="R",nets=["3V3","d"],aligned=True,ref="R2")
    monkeypatch.setattr(u.thru,"_candidates",lambda _: [slot])
    a,=u._roles(f,p,{},set())
    assert a["site"]=="lost:R2" and a["block"]
    assert not list(u._roles(f,p,{},{"d"}))
    p["R3"]=passive("d","3V3","4.7k")
    assert not list(u._roles(f,p,{},set()))


def test_open_contact_is_not_a_missing_device():
    doc=shared()
    net=doc["brd"].find(".//signal")
    net.remove(net.find("contactref"))
    assert not u.inspect(raw(doc),raw(doc))["alerts"]


@pytest.mark.skipif(os.environ.get("REPLAY_PREVIOUS_BRANCHES")!="1",reason="local prior archives only")
@pytest.mark.parametrize("series",["intentpair09","loop09","limits09"])
def test_history(series):
    """Reporting only, no expectations about performance on future projects."""
    root=Path(__file__).resolve().parents[2]/"artifacts"/series/"run1"
    report,path,arm={
        "intentpair09":("pair-report.json","loops/{k}/extended","C"),
        "loop09":("loop-report.json","loops/{k}/retained","C"),
        "limits09":("results.json","revised/{k}/updated/candidate","final")
    }[series]
    counts=Counter()
    for r in json.loads((root/report).read_bytes())["rows"]:
        if r["group"]!="main":
            continue
        k=r["id"]
        candidate=root/path.format(k=k)
        exists=(candidate/"board.sch").is_file()
        if not exists and r["truth"]:
            continue
        source=read(root/"inbox"/k)
        wide=(r["wide"] if series=="limits09"
              else json.loads((root/"revised"/k/"staged.json").read_bytes())["new"]["wide"])
        if not r["truth"]:
            a=u.inspect(source,source,wide)["alerts"]
            counts["clean"]+=1
            counts["cleanAlert"]+=bool(a)
            counts["cleanBlocked"]+=any(x["block"] for x in a)
        if exists:
            alerts=u.inspect(source,read(candidate),wide)["alerts"]
            blocked=any(x["block"] for x in alerts)
            ok=r["candidate"]["ok"] if series=="limits09" else r["previewOK"]
            group="goodPreview" if ok else "badPreview"
            counts[group]+=1
            counts[group+"Blocked"]+=blocked
            if r[arm]["written"]:
                category="releasedCorrect" if r[arm]["ok"] else "releasedWrong"
                counts[category]+=1
                counts[category+"Blocked"]+=blocked
    assert counts["clean"]==36
    print(series,dict(counts))
