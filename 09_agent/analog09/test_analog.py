"""Offline electrical, integrity and failure-path checks."""
from copy import deepcopy
import math
import pytest

from analog_net import (HERE, parse, pack, evaluate, passing, plan, verify_edit, transact)
from fixtures_analog import build,truth
from trial_analog import LOCK,load,create,manifest,canonical,code,question,sha
from eagle_copy import patch,quantity,REGISTRY
from repair_review import options
from project_trial import specs


def net():
    return dict(rails={"GND":0,"V":5},parts={
        "R1":dict(nodes=["V","MID"],kind="R",value=2000,tol=0),
        "R2":dict(nodes=["MID","GND"],kind="R",value=1000,tol=0)},
        loads={},allow={"R1":[1000,2000,3000]},
        checks={"output":dict(mode="volts",node="MID",min=2.4,max=2.6)})


def test_divider_and_load():
    b = net()
    assert evaluate(b)["output"]["nominal"]==pytest.approx(5/3)
    b["loads"]["MID"]=0.001
    assert evaluate(b)["output"]["nominal"]==pytest.approx(1)
    assert not passing(evaluate(b))


def test_two_node_solution():
    b = net()
    b["parts"]["R1"]["nodes"][0]="X"
    b["parts"]["R3"]=dict(nodes=["V","X"],kind="R",value=2000,tol=0)
    assert evaluate(b)["output"]["nominal"]==pytest.approx(1)


def test_single_pole():
    b = net()
    b["parts"]["R2"].update(kind="C",value=1e-6)
    b["checks"]["output"].update(mode="gain",input="V",hz=1/(2*math.pi*.002))
    assert evaluate(b)["output"]["nominal"]==pytest.approx(2**-.5)


def test_tolerance_violation():
    b = net()
    b["parts"]["R1"].update(value=1000,tol=.1)
    r = evaluate(b)["output"]
    assert r["state"]=="fault" and r["nominal"]==pytest.approx(2.5)


def test_floating_and_invalid():
    b = net()
    b["parts"]["R3"]=dict(kind="R",nodes=["A","B"],value=1,tol=0)
    with pytest.raises(ValueError,match="singular"):
        evaluate(b)
    with pytest.raises(ValueError,match="duplicate"):
        parse('{"R":1,"R":2}')


@pytest.mark.parametrize("bad",[0,-1,float("nan"),float("inf"),"1k",False])
def test_bad_value(bad):
    b=net()
    b["parts"]["R1"]["value"]=bad
    with pytest.raises(ValueError):
        evaluate(b)


def test_ambiguity_and_lock():
    b=net()
    b["allow"]["R1"].append(990)
    assert plan(b)==("ambiguous",None)
    assert len(options(b)["options"])==2
    b["allow"]={}
    assert plan(b)==("no-authorized-solution",None)


def test_protect_second_requirement():
    b=net()
    assert plan(b)==("candidate",("R1",1000))
    b["checks"]["loss"]=dict(mode="watts",resistor="R2",min=0,max=0.004)
    assert plan(b)[1] is None


def test_persist_and_refuse_overwrite(tmp_path):
    src=tmp_path/"input.json"
    out=tmp_path/"out"
    src.write_bytes(pack(net()))
    assert transact(src,out)["applied"]
    assert passing(evaluate(load(out/"copy.json")))
    assert load(src)==net()
    with pytest.raises(FileExistsError):
        transact(src,out)


def test_rollback_and_collateral(tmp_path):
    src=tmp_path/"input.json"
    out=tmp_path/"out"
    src.write_bytes(pack(net()))
    def corrupt(before,after,change):
        after["parts"]["R2"]["tol"]=.001
        verify_edit(before,after,change)
    with pytest.raises(ValueError,match="unselected"):
        transact(src,out,check=corrupt)
    assert (out/"copy.json").read_bytes()==src.read_bytes()==pack(net())
    assert not (out/"staged.json").exists()


def test_patch_preserves_others():
    pair={"sch":b'<part name="R1" value="10k"/><part name="R10" value="10k"/>',
          "brd":b'<element name="R1" value="10k"/>'}
    changed=patch(pair,"R1","10k","22k")
    assert patch(changed,"R1","22k","10k")==pair
    assert b'R10" value="10k"' in changed["sch"]
    with pytest.raises(ValueError):
        patch(pair,"R1","1k","22k")


def test_fixture_catalogues():
    assert len(REGISTRY)==len(specs())==4
    for groups in specs():
        for item in groups:
            for ref,values in item["stock"].items():
                assert ref in item["refs"] and len(set(map(quantity,values)))==3


def test_frozen_inputs(tmp_path):
    from post_trial import post_trial
    config=load(LOCK)
    assert post_trial(config["code"])==code()
    label=create(tmp_path/"cases")
    assert manifest(tmp_path/"cases")==config["inputs"]
    assert canonical(label)==config["labels"]
    assert len(set(config["topologies"].values()))==30
    for k,(b,_) in build().items():
        req=question(b)
        assert canonical(req)==config["requests"][k]
        assert "allow" not in str(req) and "truth" not in str(req)


@pytest.mark.parametrize("k",sorted(build()))
def test_closed_form_replay(k):
    b,y=build()[k]
    expected=truth(b,y)
    result=evaluate(b)["spec"]
    for field in ("nominal","low","high"):
        assert result[field]==pytest.approx(expected[field],abs=1e-10)
    assert result["state"]==expected["state"]
    action,change=plan(b)
    if change:
        after=deepcopy(b)
        after["parts"][change[0]]["value"]=change[1]
        verify_edit(b,after,change)
        assert truth(after,y)["state"]=="pass"


def test_summary_versions():
    assert load(HERE/"paired.json")["freeze"]==sha(LOCK)
    for name,digest in load(HERE/"projects.json")["version"].items():
        assert sha(HERE/name)==digest
