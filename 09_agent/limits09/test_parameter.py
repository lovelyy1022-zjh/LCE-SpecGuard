"""No network. Tests of bounds, available evidence and the independent XML reader."""
from pathlib import Path
from math import pi
from fractions import Fraction
import sys

import pytest
sys.path.insert(0,str(Path(__file__).resolve().parent))
import parameter as par
import reaudit
from reblind09.test_reblind_equivalence import raw, fixture


def test_i2c_parallel_and_rise():
    branch=dict(mode="i2c",sameOhm=[4700],railV=3.3,pin="SDA",maxRiseS=1e-6,shuntF=100e-12)
    win=par.intersection([par.inverse(branch)])
    assert win["min"]==pytest.approx(1/(.003/2.9-1/4700))
    assert win["max"] is None
    assert not par.fits(1000,win)
    assert par.fits(4700,win)
    branch.update(sameOhm=[100])
    assert not par.intersection([par.inverse(branch)])["satisfiable"]
    branch.update(sameOhm=[],shuntF=1e-9,maxRiseS=300e-9)
    assert not par.intersection([par.inverse(branch)])["satisfiable"]


def test_network_cap_minimum():
    c=dict(mode="regulator_output",minTotalF=1e-6,parallelF=.1e-6)
    w=par.intersection([par.inverse(c)])
    assert w["min"]==pytest.approx(900000)
    assert par.fits(900000,w) and not par.fits(470000,w)
    assert w["target"] is None
    assert par.inverse(dict(mode="hold_current",parallelF=0)) is None


def test_effective_values_and_incompatible_limits():
    expect=par.intersection([par.inverse(dict(mode="usb_rd"))])
    assert expect["target"]==5100 and par.fits(4080,expect) and par.fits(6120,expect)
    other=par.inverse(dict(mode="usb_series",nominalOhm=27))
    assert not par.intersection([other,par.inverse(dict(mode="usb_rd"))])["satisfiable"]


@pytest.mark.parametrize("upper,value",[(True,30000),(False,10000/3)])
def test_divider(upper,value):
    leg=dict(mode="divider",upperTarget=upper,peerOhm=10000,railV=4)
    assert par.inverse(leg) is None
    leg["tapRangeV"]=[1,1]
    lo,hi,_,_=par.inverse(leg)
    assert lo==pytest.approx(value) and hi==pytest.approx(value)


def test_frequency_and_hold_up():
    c=dict(mode="lowpass",resistanceOhm=1000,parallelF=1e-9)
    assert par.inverse(c) is None
    c["bandHz"]=[100,200]
    assert par.inverse(c)[0]==pytest.approx((1/(400*pi*1000)-1e-9)*1e12)
    t=dict(mode="hold_current",currentA=.01,railV=5,requiredHoldS=.001,parallelF=10e-6)
    assert par.inverse(t)[0]==pytest.approx(30e6)


def test_unselected_xml_and_rating():
    a,b=fixture(),fixture()
    a["brd"].find(".//element").set("value","1uF")
    assert not reaudit.verify_delta(raw(a),raw(b),["value:C1"])
    b["brd"].find(".//wire").set("x1","1")
    assert "collateral XML drift" in reaudit.verify_delta(raw(a),raw(b),["value:C1"])


def test_untrusted_additions():
    a,b=fixture(),fixture()
    assert reaudit.verify_delta(raw(a),raw(b),["lost:C1"])
    assert reaudit.verify_delta(raw(a),raw(b),["open:C1.7"])
    assert reaudit.verify_delta(raw(a),raw(b),[])


def test_input_and_reread_have_distinct_estimate_keys(monkeypatch):
    monkeypatch.setattr(par,"profile",lambda *args: par.intersection([(4080,6120,5100,"usb_rd")]))
    data=raw(fixture())
    facts,parts,_=reaudit.analyze(data)
    for mask in ({"preferred":5100},{"estimate":5100}):
        assert par.all_profiles(facts,parts,{"R3":mask})["R3"]["agreesWithMask"]
    assert not par.all_profiles(facts,parts,{})["R3"]["agreesWithMask"]
    reaudit.inspect_input(data,{"R3":{"estimate":5100}})


def test_masked_nominal_alone_does_not_authorize():
    fake=dict(estimated=1,low=1,high=10000,preferred=5100,basis="device_function")
    p={"kind":"R","pads":{"1":("CC1",["CC1"]),"2":("GND",["GND"])}}
    f={"devices":[]}
    assert not par.supported_slot(f,p,par.intersection([]),fake,fake,[],{5100},[{}])
    assert not par.supported_slot(f,p,par.intersection([]),fake,fake,
                                  [(Fraction(5100),"pulldown","pin","first")],{5100},[{}])
