"""Offline safety and separation cases. Only synthetic and previous-release fixtures."""
import json
from copy import deepcopy
from pathlib import Path
import sys

import pytest
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import independent_scan as scan
import trial_run as run
from trial_inputs import analyze
from test_order_controls import raw,prepare,SPECS


@pytest.mark.parametrize("alert",["common:R1","open:R1.1","lost:C2","identity:C3"])
def test_no_display_override(alert):
    findings=dict(definite=[],doubts=[alert],alerts=[alert],passives=4)
    prior=dict(plan=dict(claims=[]),suggestions=[])
    assert scan.display(prior,findings)==([],[alert])
    assert not scan.decision(findings,True)
    prior["plan"]["claims"].append(alert)
    assert scan.display(prior,findings)==([alert],[])
    assert not scan.decision(findings,True)
    assert not run.arbitration(None,None,None,None,findings,True,[])[0]


def test_invalid_review():
    inspection={"alerts":[],"passives":1}
    assert scan.decision(inspection,True) and not scan.decision(inspection,False)
    assert not scan.decision(dict(inspection,passives=0),True)
    for bad in ({},None,{"alerts":[]},{"alerts":[],"uncertain":False}):
        assert not run.arbitration(None,None,None,bad,inspection,False,["inconclusive second opinion"])[0]


def test_posterior_does_not_enter_scan():
    raw_guess={"valid":True,"estimate":10000,"interval":[1000,100000]}
    one=scan.estimates({"R9":dict(raw_guess,suspect=True,role="unknown")})
    two=scan.estimates({"R9":dict(raw_guess,suspect=False,role="divider"),"C2":{"valid":False}})
    assert one==two and set(two["R9"])=={"preferred","low","high","basis"}
    assert not scan.estimates({"R1":{"valid":True,"interval":[1]}})


@pytest.mark.parametrize("q,weak",[(4700,False),(100000,False),(5000000,True),(560,False),(0,False)])
def test_preference_only(q,weak):
    assert scan.irregular_cap(q)==weak


def test_read_without_label():
    pair=raw(prepare(SPECS[0],1,"1M"))
    original=deepcopy(pair)
    c=scan.census(pair,{})
    assert "common:R1" in c["definite"] and c["passives"]==len(analyze(pair)[1])
    assert pair==original
    assert c==scan.census(dict(reversed(list(pair.items()))),{})


def test_channels_are_disjoint(monkeypatch):
    monkeypatch.setattr(scan.dl,"wires",lambda p:set(p["nets"]))
    monkeypatch.setattr(scan.dl,"joined",lambda p:True)
    monkeypatch.setattr(scan.dl,"value",lambda p:p["value"])
    parts={"R"+str(k):dict(kind="R",pkg="0402",nets=("N"+str(k),"GND"),value=100)
           for k in range(4)}
    facts={"devices":[]}
    parts["R0"]["value"]=100000
    assert scan.neighbors(facts,parts)=={"R0":100}
    parts["R0"]["value"]=1000
    assert scan.neighbors(facts,parts)=={"R0":100}
    parts["R3"]["nets"]=parts["R2"]["nets"]
    assert not scan.neighbors(facts,parts)


def test_tamper_or_missing_review(tmp_path):
    import trial_flow
    (tmp_path/"freeze.json").write_text("{}")
    trial_flow.stamp(tmp_path,True)
    (tmp_path/"freeze.json").write_text('{"x":1}')
    with pytest.raises(ValueError,match="changed repair"):
        trial_flow.stamp(tmp_path)

def test_manual_never_authorizes(tmp_path):
    import view_board
    src=tmp_path/"src"
    data=raw(prepare(SPECS[0],1,"1M"))
    run.gate.snapshot(src,data)
    for bad in (src,src/"inside"):
        with pytest.raises(ValueError):
            view_board.inspect(src,bad)
    dest=tmp_path/"audit"
    summary=view_board.inspect(src,dest)
    assert summary["approval"]=="manual" and not summary["modelCalled"]
    assert summary["initial"]["alerts"] and "selected" in summary["copies"]
    assert view_board.pair(src)==data and view_board.pair(dest/"selected")!=data
    with pytest.raises(ValueError):
        view_board.inspect(src,dest)
    with pytest.raises(ValueError):
        view_board.inspect(src,board="unknown")
