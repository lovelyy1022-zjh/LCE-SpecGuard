"""Public offline tests. No private project, network or model required."""
from copy import deepcopy
import json
import socket

import pytest
from logic_graph import (Circuit, audit, HERE, BME, TIMER, TP, NOT, UNKNOWN, identify, read)
from catalog_scale import encode, shape, canonical
from pairs_graph import generate
from trial_graph import LOCK, materialize, sources, manifest, question
from review_graph import review_case
from score_graph import verify_pair
from inject_graph import variants, transaction, delta

PILOT = generate(True)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny(*args,**kwargs):
        pytest.fail("network access")
    monkeypatch.setattr(socket.socket,"connect",deny)


def sample(task="address",need_gate=True):
    return deepcopy(next((b,c,y) for b,c,y in PILOT.values() if c["task"]==task and
                  (not need_gate or y["scope"]=="extended")))


def part(b,ref):
    return next(x for x in b["components"] if x["designator"]==ref)


def reindex(b):
    nets = {}
    for p in b["components"]:
        for t in p["pins"]:
            if t["net"]:
                nets.setdefault(t["net"],[]).append(p["designator"]+"."+t["pinNumber"])
    b["nets"] = [dict(net=n,pins=v) for n,v in nets.items()]


def test_rebuild_lock(tmp_path):
    from post_trial import post_trial
    lock = read(LOCK)
    assert post_trial(lock["code"])==sources()
    assert canonical(materialize(tmp_path/"cases"))==lock["labels"]
    assert manifest(tmp_path/"cases")==lock["inputs"]
    assert len({m["shape"] for m in lock["cases"].values()})==48
    assert len({m["requestHash"] for m in lock["cases"].values()})==48
    assert not {shape(b) for b,c,y in PILOT.values()}&{m["shape"] for m in lock["cases"].values()}


@pytest.mark.parametrize("pair",list(PILOT)[::2])
def test_flip_and_unchanged(pair):
    left,right = PILOT[pair],PILOT[pair[:-1]+"b"]
    verify_pair(left,right)
    for b,c,y in [left,right]:
        before = deepcopy(b)
        result = audit(b,c["samples"],{c["ref"]:y["target"]})
        assert {ref:item["state"] for ref,item in result["states"].items()}==y["expected"]
        assert result["rules"]==y["rules"]
        assert result["readOnly"] and not result["executed"] and not result["ready"]
        assert b==before
        raw = json.dumps(question(b,c))
        assert all(x not in raw for x in ("expected","edited","scope","target","rules"))
        shuffled = deepcopy(b)
        shuffled["components"].reverse()
        for p in shuffled["components"]:
            p["pins"].reverse()
        assert Circuit(shuffled,c["samples"]).solve()==Circuit(b,c["samples"]).solve()
        check = "match" if y["expected"][c["ref"]]==y["target"] else "review"
        assert result["states"][c["ref"]]["check"]==check


@pytest.mark.parametrize("mode",["loop","two","open","unknown","mismatch","bad_supply"])
def test_ambiguous_cone_does_not_hide_other_devices(mode):
    b,c,y = sample()
    dest = part(b,c["ref"])["pins"][4]
    gate = next(x for x in b["components"] if any(t["net"]==dest["net"] and
                t["pinName"].endswith("Y") for t in x["pins"]))
    out = next(t for t in gate["pins"] if t["net"]==dest["net"] and t["pinName"].endswith("Y"))
    src = next(t for t in gate["pins"] if t["pinName"]==out["pinName"][0]+"A")
    if mode=="loop":
        src["net"] = dest["net"]
    elif mode=="two":
        next(t for t in gate["pins"] if t["pinName"].endswith("Y") and not t["net"])["net"] = dest["net"]
    elif mode=="open":
        out["net"] = None
    elif mode=="mismatch":
        src["net"] = "5V"
    elif mode=="bad_supply":
        gate["pins"][13]["net"] = "GND"
    else:
        gate["name"] = "generic"
    reindex(b)
    result = Circuit(b,c["samples"]).solve()
    assert result[c["ref"]]["state"]==UNKNOWN
    assert all(result[r]["state"]==v for r,v in y["expected"].items() if r!=c["ref"])


def test_hysteresis_and_reset_priority():
    b,c,y = sample()
    timer = next(p for p in b["components"] if identify(p)==TIMER)
    ref = timer["designator"]
    for u in (1500,2000,3000):
        samples = {ref:dict(control_mV=3000,node_mV=u)}
        assert Circuit(b,samples).solve()[ref]["state"]==UNKNOWN
    timer["pins"][3]["net"]="GND"
    reindex(b)
    assert Circuit(b,{}).solve()[ref]["state"]=="low"


def test_timer_drives_charger_and_fanout():
    b,c,y = sample()
    timer = next(p for p in b["components"] if identify(p)==TIMER)
    charger = next(p for p in b["components"] if identify(p)==TP)
    other = deepcopy(charger)
    other["designator"]="U99999"
    b["components"].append(other)
    for p in (charger,other):
        p["pins"][7]["net"]="LINK"
    timer["pins"][2]["net"]="LINK"
    reindex(b)
    for raw,value in [(800,"enabled"),(3900,"disabled")]:
        samples = {timer["designator"]:dict(control_mV=3000,node_mV=raw)}
        rows = Circuit(b,samples).solve()
        assert all(rows[p["designator"]]["state"]==value for p in (charger,other))


def test_reject_inconsistent_index():
    b,c,y = sample()
    b["nets"][0]["pins"].pop()
    with pytest.raises(ValueError):
        Circuit(b,c["samples"])


def test_invalid_model_preserves_proof(monkeypatch):
    import review_graph
    monkeypatch.setattr(review_graph,"check",lambda m:None)
    monkeypatch.setattr(review_graph,"api",lambda *a:{})
    b,c,y = sample()
    r = review_case(dict(board=b,scenario=c),"qwen3:4b")
    assert r["advisory"]["state"]=="unknown" and r["states"][c["ref"]]["state"]==y["expected"][c["ref"]]


def test_delta_excludes_baseline():
    assert delta({"x","y"},{"y","z","w"},{"z","u"})==dict(
        wanted=["u","z"],found=["z"],missed=["u"],unexpected=["w"],lost=["x"])


def test_combination_rollback(tmp_path):
    b,c,y = sample()
    ref = next(x["designator"] for x in b["components"] if x["designator"].startswith("R"))
    src = tmp_path/"before.json"
    src.write_bytes(encode(b))
    def fail(obj):
        assert obj!=b
        raise RuntimeError("fail after second edit")
    with pytest.raises(RuntimeError):
        transaction(tmp_path/"sandbox",src,[(0,"replace",(ref,"33k"),None),(0,"reorder",(),None)],fail)
    assert (tmp_path/"sandbox"/"work.json").read_bytes()==src.read_bytes()==encode(b)


def test_expanded_plan():
    cases = list(variants())
    assert len(cases)==59 and sum(len(x) for k,x in cases if k!="control")==73
    assert len({canonical(x) for _,x in cases})==len(cases)
