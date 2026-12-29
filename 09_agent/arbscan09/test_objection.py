"""Protocol, individual objections, isolation and fail-closed billing."""
from copy import deepcopy
from pathlib import Path
import json
import sys

import pytest
sys.path.insert(0,str(Path(__file__).resolve().parent))
import compact_review as review
import objection as arb
import resume_history as replay
from recount_bench import outcomes


def body():
    return dict(devices=[],passives=[
        ["R1","10k","10k","R","0603",["1","VCC",["VCC"]],["2","N$1",[]]],
        ["C4","0.1u","100n","C","0603",["1","G",["G"]],["2","N$1",["N$1"]]]],
        spans=[["C2","paired",["G","VCC"],"0603"]])


def test_local_and_remote_share_contract():
    job=dict(messages=[dict(role="system",content=review.chain.AUDIT),
                       dict(role="user",content=json.dumps(body()))],format=review.chain.FORMAT)
    req,m=review.project(review.chain.sol.body(job))
    fmt=json.loads(req)["response_format"]["json_schema"]
    assert fmt["strict"] and set(fmt["schema"]["properties"]["ids"]["items"]["enum"])==set(m)
    assert set(m)=={"V1","C1","V2","C2","O1.2","L1"}
    result=review.decode(m,dict(ids=["O1.2","L1"],uncertain=False))
    assert review.chain.model_sites(result)=={"open:R1.2","lost:C2"}
    assert "N$1" not in json.dumps(result)
    assert not review.decode(m,dict(ids=[],uncertain=False))["uncertain"]
    assert review.decode(m,dict(ids=[],uncertain=True))["uncertain"]


@pytest.mark.parametrize("bad",[None,{},{"ids":[]},{"ids":["N$1"],"uncertain":False},
    {"ids":["O1.1"],"uncertain":False},{"ids":[1],"uncertain":False},
    {"ids":["V1","V1"],"uncertain":False},{"ids":["V2"],"uncertain":1},
    {"ids":[],"uncertain":False,"alerts":[]},{"ids":"V1","uncertain":False}])
def test_bad_output_is_never_clean(bad):
    assert review.decode(review.choices(body()),bad) is None


def test_exact_contact_and_cross_net(monkeypatch):
    parts=dict(R1=dict(ambiguous=False,pads={"2":("VCC",["VCC"])}))
    monkeypatch.setattr(arb.dl,"joined",lambda p:True)
    def clear(site,block=()):
        return arb.adjudicate_site(site,parts,{}, {},block)[0]
    assert clear("open:R1.2")
    assert not clear("open:R1.1") and not clear("open:R2.2")
    assert not clear("open:R1.2",{"open:R1.2"})
    parts["R1"]["pads"]["2"][1].append("GND")
    assert not clear("open:R1.2")


def test_agreement_does_not_clear_common(monkeypatch):
    parts=dict(R1=dict(ambiguous=False))
    monkeypatch.setattr(arb.dl,"joined",lambda p:True)
    monkeypatch.setattr(arb.dl,"value",lambda p:100)
    def clear(site,orders={},proofs={}):
        return arb.adjudicate_site(site,parts,proofs,orders,set())[0]
    assert clear("value:R1")
    assert not clear("common:R1") and not clear("lost:R1")
    assert not clear("common:R1",dict(R1=dict(selected=False,q=100)))
    assert not clear("common:R1",dict(R1=dict(selected=True,q=101)))
    assert clear("common:R1",dict(R1=dict(selected=True,q=100)))
    assert not clear("common:R1",dict(R1=dict(selected=True,q=100)),dict(R1=dict(conflict=True)))


def test_gap_never_masks_a_second_source():
    inv=dict(alerts=["lost:R1","lost:C1","open:C3.2"],
      reasons={"lost:R1":["unresolved numbering gap"],"lost:C1":["structural or electrical",
               "number gap with free trace and drawing"],"open:C3.2":["physical attachment"]})
    assert arb.rank(inv)=={"lost:R1"}


def test_unconfirmed_recipient_disables_batch(tmp_path):
    (tmp_path/"key.started").write_text(review.sha(b"test"),"ascii")
    with pytest.raises(ValueError,match="unresolved attempt"):
        replay.reconcile({"key":dict(raw=b"test")},tmp_path)


def test_bad_response_does_not_promote():
    branch=dict(plan=dict(barriers=[],proposal=True))
    assert not arb.resolve(None,None,branch,None,None)[0]
    assert not arb.resolve(None,None,branch,dict(alerts=[]),None)[0]


def test_totals_distinguish_correct_edits_and_correct_board():
    row=dict(truth=["open:R1.1","lost:C2"],C=dict(sites=["open:R1.1"],offered=True,
             written=True,correct=False,ok=False))
    good=deepcopy(row)
    good["C"].update(correct=True,written=False)
    totals=outcomes([row,good],"C")
    assert totals["misrepair"]==totals["falseReject"]==1
    assert totals["located"]==2 and totals["locations"]==4 and totals["repaired"]==0
