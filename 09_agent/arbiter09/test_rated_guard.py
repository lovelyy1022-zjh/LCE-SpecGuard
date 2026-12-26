from pathlib import Path
import sys
from fractions import Fraction
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
from rated_guard import rated, unchanged, reset_review, residual


@pytest.mark.parametrize("kind,mark,n,limit",[
    ("C","10uF/16V",10000000,16), ("C","22uF,6.3V",22000000,Fraction(63,10)),
    ("C","100/6VuF",100000000,6), ("R","1.74 0.25W",Fraction(174,100),Fraction(1,4)),
    ("R","4K7",4700,None)
])
def test_rating(kind,mark,n,limit):
    assert rated(mark,kind)[:2]==(n,limit)


@pytest.mark.parametrize("kind,mark",[("C","100/6V"),("R","1.74 0.25V"),("C","1uF,0V"),
                                       ("R","0.125W"),("R","1/4W"),("C","1uF/10V/16V")])
def test_no_unverified_units(kind,mark):
    assert rated(mark,kind) is None


def part(kind,mark,a="GND",b="S"):
    return dict(sch=mark,pcb=mark,kind=kind,library="passive",pkg="0603",ambiguous=False,
                pads={"1":(a,[a]),"2":(b,[b])})


def test_unchanged():
    p=part("C","1uF/6V")
    evidence=dict(connected=True)
    assert unchanged(p,p,evidence)
    assert not unchanged(p,p,dict(connected=False))
    assert not unchanged(p,part("C","1uF/10V"),evidence)
    assert not unchanged(p,part("C","1uF"),evidence)
    assert not unchanged(p,dict(p,ambiguous=True),evidence)


def test_reset_needs_both_switch_and_cap():
    facts={"devices":[("button","",(("x","S"),("y","GND"))),("controller","",(("RESET","S"),))]}
    p={"C1":part("C","10nF")}
    assert reset_review(facts,p)
    assert not reset_review(facts,{})
    assert not reset_review(facts,dict(p,R1=part("R","10k","VCC","S")))


def test_voltage_and_impedance():
    facts={"devices":[]}
    p=dict(C1=part("C","1uF/16V"),C2=part("C","1nF"))
    assert residual(facts,p,{"C2":{"extreme":True}})
    assert not residual(facts,p,{})
    w={"R1":dict(extreme=True,role="pulldown",interval=[1000,10000],fixedMatch=False)}
    assert residual(facts,dict(R1=part("R","1")),w)
    assert not residual(facts,dict(R1=part("R","1k")),w)
