from pathlib import Path
from math import pi
import runpy
import pytest

pytest.importorskip("shapely",minversion="2.1.0")


grade=runpy.run_path(str(Path(__file__).with_name("grade_fill.py")))
region=grade["region"]
outline=grade["outline"]


def test_actual_cutout_excludes_center():
    square=[0,0,"L",10,0,10,10,0,10,0,0]
    hole=[4,5,"ARC",180,6,5,"ARC",180,4,5]
    g=region(dict(fill=True,width=0,paths=[square,hole]))
    assert g.area==pytest.approx(10000-100*pi,abs=.025)
    assert len(g.interiors)==1
    assert outline(hole,1)[90]==pytest.approx((50,40))


def test_thermal_bridge_has_nonzero_width():
    bridge=region(dict(fill=False,width=1,paths=[[0,0,"L",5,0]]))
    assert bridge.area==pytest.approx(500+25*pi,abs=.01)
    assert bridge.bounds==pytest.approx((-5,-5,55,5))


@pytest.mark.parametrize("bad",[
    dict(fill=True,width=0,paths=[]),
    dict(fill=False,width=0,paths=[[0,0,"L",1,2]]),
    dict(fill=True,width=0,paths=[[0,0,"ARC",0,1,2]]),
    dict(fill=True,width=0,paths=[[0,0,"C",1,1,2,2,3,3]]),
    dict(fill=True,width=0,paths=[[0,0,"L",1,0,0,1],[5,5,"L",6,5,6,6]])
])
def test_invalid_geometry_stops(bad):
    with pytest.raises(ValueError):
        region(bad)


def test_wrong_domain_is_not_scored():
    b=dict(vias=[],lines=[],counts=dict(arcs=0))
    with pytest.raises(ValueError):
        grade["measure"](dict(board=b,copper=[dict(layer=2,net="GND")]),"target")
    b["lines"]=[dict(net="GND")]
    with pytest.raises(ValueError):
        grade["measure"](dict(board=b,copper=[]),"target")
