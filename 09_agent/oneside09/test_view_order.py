"""Order previews are advisory, including when an exact manufacturer is present."""
from pathlib import Path
import json
import sys

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import view_order as order
from single_inputs import digest
from test_one_proof import items, attach, translator, raw


@pytest.mark.parametrize("kind,maker,code,expected", [
    ("C","AVX","TAJA475K006RNJ",("AVX TAJ","1206",4700000,6.3)),
    ("C","AVX","TAJA475K009RNJ",None),
    ("C","AVX","TAJA475K006RNJX",None),
    ("R","UNIROYAL","0805W8F3301T5E",("Uni-Royal W8F","0805",3300,None)),
    ("R","UNIROYAL","0805W8J3301T5E",None),
    ("R","UNIROYAL","0805W8F3309T5E",None),
    ("C","FENGHUA","0805B104K500NT",("Fenghua X7R","0805",100000,50)),
    ("C","FENGHUA","0805B104K501NT",None),
    ("R",None,"0805W8F3301T5E",None),
    ("R","OTHER","RC0603FR-0712KL",None),
    ("C","AVX","0805B104K500NT",None),
])
def test_families(kind, maker, code, expected):
    assert order.decode(kind, maker, code) == expected


def test_sizes_must_agree():
    assert order.package("R","I0805-M2012-R","Uni-Royal W8F")=="0805"
    assert not order.package("C","I0805-M2012-R","Fenghua X7R")
    assert not order.package("R","I0805-M1608-R","Uni-Royal W8F")
    assert not order.package("C","I1206-M3216-C","AVX TAJ")


@pytest.mark.parametrize("issue",["different","mismatch","both","technology","changed","synthesized"])
def test_advisory_declines(issue):
    doc = translator(choice="1K" if issue=="technology" else "10K")
    part, elem = items(doc)
    attach(elem)
    if issue=="different":
        attach(part,mpn="RC0603FR-071KL")
    if issue=="mismatch":
        part.set("value","50k")
    if issue=="both":
        attach(part)
    if issue=="changed":
        for node in (part,elem):
            node.set("value","10K")
    if issue=="synthesized":
        doc = translator(ref="R90003")
        attach(items(doc,"R90003")[1])
    with pytest.raises(ValueError):
        order.preview(raw(doc), ["R90003" if issue=="synthesized" else "R1"])


@pytest.mark.parametrize("brand",[True,False])
def test_manual_copy_and_refusal_to_overwrite(brand,tmp_path):
    doc = translator()
    part = items(doc)[0]
    attach(part)
    if not brand:
        part.remove(part.find("attribute[@name='Manufacturer']"))
    original = raw(doc)
    src = tmp_path/"input"
    out = tmp_path/"review"
    order.gate.snapshot(src,original)
    record = order.run(src, ["R1"], out)
    assert record["approval"]=="manual"
    row = record["hypotheses"]["R1"]
    assert row["manufacturerPresent"]==brand and row["q"]==10000 and row["side"]=="sch"
    assert "RC0603FR" not in json.dumps(record)
    assert order.pair(src)==original
    new = order.pair(out/"manual")
    assert not order.inspect(new)["R1"]["discrepancy"]
    assert order.verified(original,new,["common:R1"])
    with pytest.raises(ValueError):
        order.run(src,["R1"],out)
    assert order.pair(out/"manual")==new and order.pair(src)==original
    with pytest.raises(ValueError):
        order.preview(original,["R1","R1"])


def test_replay_is_separate_from_the_decision_ledger():
    replay = json.loads((HERE/"order.json").read_bytes())
    origin = json.loads((HERE/"challenge.json").read_bytes())
    assert replay["stage"]=="development only after disclosure"
    assert replay["seal"]==origin["source"]
    for n,v in replay["code"].items():
        assert digest(HERE/n)==v
    for name,n in (("challenge",44),("main",240),("residual",48)):
        r = replay["results"][name]
        assert r["cases"]==n
        assert r["proposed"]==r["matches"]+r["extra"]
        assert 0<=r["correct"]<=r["matches"]<=r["locations"]
        assert r["withManufacturer"]<=r["proposed"]
