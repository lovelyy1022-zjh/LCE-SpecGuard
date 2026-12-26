"""Offline checks. No editor access, model invocation or private snapshots required."""
from copy import deepcopy
import json
import socket
import pytest

from catalog_scale import (BME, TP, AHC, AMP, HCT, MCU, TIMER, EXTRA, HERE, limit,
                           sha, encode, read, shape, canonical, identify)
from cases_scale import cases
from trial_scale import LOCK, code, inputs
from scale import MODELS, compare, decode, request, electrical, projection
from copy_scale import exercise, changes, edit
from review_scale import derive, analyze, evidence
from score_scale import metrics, paired
from split_scale import questions


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny(*args,**kwargs):
        pytest.fail("unexpected network access")
    monkeypatch.setattr(socket.socket,"connect",deny)


def test_lock():
    from post_trial import post_trial
    lock = read(LOCK)
    assert post_trial(lock["code"])==code()
    assert lock["models"]==MODELS
    assert lock["key"]==sha(HERE/"key.json")
    assert (lock["priorBoards"],lock["priorRequests"])==(84,1159)
    assert len(lock["manuals"])==8
    assert len(lock["boards"])==len({v["graph"] for v in lock["boards"].values()})==16
    assert len({v["requestHash"] for v in lock["boards"].values()})==16


@pytest.mark.parametrize("key",list(cases()))
def test_circuits(key):
    b,c,y = cases()[key]
    meta = read(LOCK)["boards"][key]
    assert inputs(key,meta)==[b,c]
    assert y==read(HERE/"key.json")[key]
    assert shape(b)==meta["graph"]
    assert canonical(request(b,c))==meta["requestHash"]
    assert electrical(b)==y["rules"]
    assert derive(b,c)==y["expected"]
    assert set(questions(b,c))==set(y["expected"])
    for req in [request(b,c),*questions(b,c).values()]:
        assert not req["think"] and not req["stream"]
        text = json.dumps(req)
        assert not any(k in text for k in ("requiredTarget","expected","rules","fault","verdict",key+".board"))
    before = deepcopy(b)
    result = analyze(b,c,y["required"])
    assert result["derived"]==y["expected"]
    assert b==before and result["readOnly"] and not result["ready"] and not result["executed"]
    assert not result.get("advisory")


def test_manual_limits():
    assert limit(HCT,"inputLimit",5.1,5)=="outside"
    assert limit(AHC,"inputLimit",5.1,3.3)=="pass"
    assert limit(AMP,"supply",2.5)=="outside"
    assert limit(BME,"io",None)=="pending"
    assert limit(BME,"io",5)=="outside"
    assert EXTRA[MCU]["verification"]=="online"
    assert EXTRA[MCU]["ft"]=={"14":False,"42":True,"43":True}


def test_mpn_mismatch():
    b,c,_ = cases()["s01"]
    sensor = next(x for x in b["components"] if x["name"]==BME)
    sensor["pins"][0]["pinName"]="VDD"
    assert identify(sensor) is None
    with pytest.raises(ValueError):
        projection(b,c)
    sensor["name"]="LMV321"
    assert identify(sensor) is None


def test_unknown_and_ambiguous():
    b,c,y = cases()["s01"]
    assert set(compare({},y["required"]).values())=={"pending"}
    req = request(b,c)
    reply = dict(model="qwen3:4b",done=True,done_reason="stop",message=dict(content=json.dumps(y["expected"])))
    assert decode("qwen3:4b",req,reply)==y["expected"]
    assert not decode("qwen3:1.7b",req,reply)
    reply["message"]["content"]='{"out":"low","out":"high","address":"0x76","ce":"enabled"}'
    assert not decode("qwen3:4b",req,reply)
    with pytest.raises(ValueError):
        compare({},dict(y["required"],out="maybe"))
    timer = next(x for x in b["components"] if x["name"]==TIMER)
    timer["pins"][3]["net"]="5V"
    c[timer["designator"]].update(control_mV=3000,node_mV=2000)
    with pytest.raises(ValueError):
        projection(b,c)


def test_changed_non_target():
    b,_,_ = cases()["s01"]
    ref = next(x["designator"] for x in b["components"] if x["name"]=="RES")
    other = deepcopy(b)
    edit(other,"replace",(ref,"22k"))
    next(x for x in other["components"] if x["designator"]!=ref)["value"]="unexpected"
    with pytest.raises(ValueError):
        changes(b,other,"replace",(ref,"22k"))


def test_rollback_after_failed_review(tmp_path):
    b,_,_ = cases()["s01"]
    src = tmp_path/"input.json"
    src.write_bytes(encode(b))
    ref = next(x["designator"] for x in b["components"] if x["name"]=="RES")
    def fail(obj):
        assert obj!=b
        raise RuntimeError("intentional")
    with pytest.raises(RuntimeError,match="intentional"):
        exercise(tmp_path/"copy",src,"replace",(ref,"22k"),fail)
    assert (tmp_path/"copy"/"working.json").read_bytes()==src.read_bytes()==encode(b)


def test_model_failure_preserves_rules(monkeypatch):
    import review_scale
    def fail(model):
        raise OSError
    monkeypatch.setattr(review_scale,"check",fail)
    b,c,y = cases()["s01"]
    result = analyze(b,c,y["required"],"qwen3:4b")
    assert result["modelError"]=="OSError" and result["derived"]==y["expected"]
    assert result["rules"]==y["rules"]


def test_metrics_and_pairs():
    a = dict(board="x",task="out",pending=True,correct=False,alert=False,fault=True)
    b = dict(a,pending=False,correct=True,alert=True)
    assert metrics([a])["recall"]==0 and metrics([a])["missed"]==1
    assert paired([a],[b])["recall"]["pp"]==100
    with pytest.raises(ValueError):
        paired([a],[dict(a,board="y")])


def test_published_scope():
    report = read(HERE/"paired.json")
    assert report["freeze"]==sha(LOCK)
    assert report["copyRegression"]["code"]==sha(HERE/"copy_scale.py")
    for arm in report["models"].values():
        assert arm["calls"]==16
        assert arm["semantic"]["defects"]==24
        assert arm["combined"]["hits"]==arm["semantic"]["hits"]+report["rules"]["hits"]
        assert arm["combined"]["correct"]==arm["semantic"]["correct"]+report["rules"]["correct"]
