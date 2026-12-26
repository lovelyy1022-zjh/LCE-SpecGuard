"""Offline checks. No editor launches, downloads or access to local projects."""
from decimal import Decimal
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from limit_fixture import HERE
from limit_public import manifest
from limit_run import decision
from limit_gate import parse,disagree,pin_scan,dangling_review


def test_compound():
    assert parse("1nF/50V","C")==Decimal("1e-9")
    assert parse("100 nF ±10% 25V","C")==Decimal("1e-7")
    assert parse("160k ±1%","R")==160000
    assert parse("2.2kΩ/1%/250mW","R")==2200
    for row in ("1k/2k","1k 10k","1k ±101%","1k ±10V","1k 1%/5%","1k50V","1uF","1k/","1k?"):
        assert parse(row,"R") is None
    assert parse("4.7uF/22uF","C") is None


def test_witnesses():
    row=dict(ref="R1",symbol="8k ±5%",land="8k ±5%",desc="阻值:4k;",catalogue="4k",
             part="partA")
    peer=dict(row,ref="R2",symbol="4k",land="4k")
    assert not disagree(row,[row])
    assert disagree(row,[row,peer])["new"]=="4k"
    assert not disagree(dict(row,land="4k"),[peer])
    assert not disagree(dict(row,catalogue="16k"),[peer])
    assert not disagree(dict(row,symbol="8k/4k",land="8k/4k"),[peer])
    assert not disagree(row,[peer,dict(peer,ref="R3",symbol="2k",land="2k")])


def test_conservative_scope():
    plan=dict(actions=[],wrong=[],opens=[dict(ref="R2")],missing=dict(review=False))
    assert decision(plan)=="eligible"
    assert decision(dict(plan,missing=dict(review=True)))=="unexplained omission"
    assert decision(dict(plan,wrong=plan["opens"]))=="overlap"
    assert decision(dict(plan,opens=plan["opens"]*2))=="ambiguous scope"


def test_sources():
    rows=list(manifest().values())
    assert len({r["sha256"] for r in rows})==len({r["repo"] for r in rows})==len(rows)
    assert all(len(r["sha256"])==len(r["licenseDigest"])==64 for r in rows)


def test_pins_need_a_matching_pair():
    part=dict(designator="C14",uniqueId="s12")
    pads=[dict(padNumber=1,net=None),dict(padNumber=2,net="GND")]
    body=dict(primitiveId="e71",designator="C14",pads=pads)
    board=dict(components=[body],pads=[dict(p,componentId="e71") for p in pads])
    lines=[dict(part,pinNumber=i+1,net=net) for i,net in enumerate(["A","GND"])]
    state=dict(attrs=[part],sch=dict(netlist=dict(rows=lines)),pcb=board)
    assert pin_scan(state)["opens"]==[dict(ref="C14",pin="1",old="",new="A")]
    lines[1]["uniqueId"]="another"
    assert not pin_scan(state)["opens"]
    lines[1]["uniqueId"]="s12"
    lines[1]["net"]="B"
    assert not pin_scan(state)["opens"]
    lines[1]["net"]="GND"
    board["pads"][0]["net"]="A"
    assert not pin_scan(state)["opens"]


def test_additional_review_requires_both_domains():
    warn=dict(rule="SHOWDANDLING",primitives=[dict(name="A",primitiveId="e5")])
    s=dict(sch=dict(wires=[dict(primitiveId="e5")]),erc=dict(violations=[warn,warn]),
           pcb=dict(lines=[dict(net="A")],pads=[dict(net="A")]))
    assert dangling_review(s)==1
    s["pcb"]["pads"].append(dict(net="A"))
    assert not dangling_review(s)
    s["pcb"]["pads"].pop()
    s["sch"]["wires"]=[]
    assert not dangling_review(s)


def test_temporary_identifier_is_advisory_only():
    from limit_verify import transient_ids
    original=dict(attrs=[dict(designator="R2",uniqueId=""),dict(designator="R3",uniqueId="")],
                  sch=dict(components=[dict(designator="R3")],netlist=dict(rows=[])))
    saved=dict(attrs=[dict(designator="R2",uniqueId="UNIQUER2"),
                      dict(designator="R3",uniqueId="UNIQUER3")])
    copy,changed=transient_ids(saved,original)
    assert changed==["R2"] and copy["attrs"][0]["uniqueId"]==""
    assert copy["attrs"][1]["uniqueId"]=="UNIQUER3"
    assert saved["attrs"][0]["uniqueId"]=="UNIQUER2"


def test_published_summary():
    from limit_verify import summarize
    data=json.loads((HERE/"summary.json").read_bytes())
    assert summarize(data["cases"])==data
    assert data["total"]["projects"]==7
    assert data["public"]["projects"]==5
    assert data["triples"]["projects"]==1
    assert data["triples"]["reopened"]==2
    assert all(r["recovered"]+r["rollback"]+(r["status"] in ("held","incomplete"))==1
               for r in data["cases"])
    assert all(not r["recovered"] or r["checksBefore"]==r["checksFinal"] for r in data["cases"])
