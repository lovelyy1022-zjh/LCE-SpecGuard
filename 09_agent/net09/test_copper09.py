"""Local geometry checks. No network or vendor files are used."""
import pytest

pytest.importorskip("shapely",minversion="2.1.0")
pytest.importorskip("sexpdata")
from shapely.geometry import box, Point
from copper import Piece, geometry, graph, zone_pieces, placement, clearance_trial


def fixture():
    return b"""(kicad_pcb (version 20241229) (layers (0 "F.Cu" signal) (2 "B.Cu" signal))
      (net 1 "GND")
      (footprint "A" (at 0 1) (pad "1" smd rect (at 0 0) (size 1 1) (layers "F.Cu") (net 1 "GND")))
      (footprint "B" (at 4 1) (pad "1" smd rect (at 0 0) (size 1 1) (layers "B.Cu") (net 1 "GND")))
      (via (at 2 1) (layers "F.Cu" "B.Cu") (size .8) (drill .25) (net 1))
      (segment (start 2 1) (end 4 1) (layer "B.Cu") (width .25) (net 1))
      (zone (net 1) (layer "F.Cu")
         (polygon (pts (xy -1 0) (xy 5 0) (xy 5 2) (xy -1 2)))
         (filled_polygon (layer "F.Cu") (pts (xy -1 0) (xy 3 0) (xy 3 2) (xy -1 2)))))"""


def test_via_connects_real_copper_only():
    pieces,stats=geometry(fixture())
    assert stats["vias"]==1
    assert graph(pieces)["missingPadLinks"]==0
    assert graph([x for x in pieces if x.kind!="via"])["missingPadLinks"]==1
    # The outline still encloses both terminals after changing the stored fill.
    changed=fixture().replace(b"(xy 3 ",b"(xy 1 ")
    assert graph(geometry(changed)[0])["missingPadLinks"]==1
    assert clearance_trial(pieces)["missingPadLinks"]==1
    assert graph(pieces)["missingPadLinks"]==0


def test_outline_alone_rejected():
    with pytest.raises(ValueError,match="missing filled"):
        geometry(fixture().replace(b"filled_polygon",b"polygon"))


def test_bridged_void_preserved():
    pts=[(0,0),(0,4),(4,4),(4,0),(0,0),(1,1),(3,1),(3,3),(1,3),(1,1),(0,0)]
    region,=zone_pieces(pts)
    assert region.area==12 and not region.intersects(Point(2,2))


def test_overlap_is_layer_specific():
    plane=Piece("F.Cu","P",box(0,0,2,2),"fill")
    underside=Piece("B.Cu","Q",box(1,1,2,2),"pad")
    assert graph([plane,underside])["crossNetPairs"]==0
    other=Piece("F.Cu","Q",box(1,1,2,2),"pad")
    assert graph([plane,other])["crossNetPairs"]==1
    bridge=Piece("F.Cu","",box(1,1,4,2),"trace")
    far=Piece("F.Cu","Q",box(3,0,5,2),"pad")
    assert graph([plane,bridge,far])["mixedComponents"]==1


def test_island_and_thermal():
    pieces=[Piece("F.Cu","G",box(-1,-1,1,1),"pad"),
            Piece("F.Cu","G",box(-3,-.15,3,.15),"fill"),
            Piece("F.Cu","G",box(-.15,-3,.15,3),"fill"),
            Piece("F.Cu","G",box(5,5,6,6),"fill")]
    a=graph(pieces)
    assert a["apparentSpokePads"]==1 and a["emptyIslands"]==1
    assert a["floatingFillGroups"]==1 and a["missingPadLinks"]==0


def test_rotation_and_drill():
    assert placement((1,0),(3,2),90)==pytest.approx((3,1))
    pieces,_=geometry(fixture())
    assert not any(x.shape.contains(Point(2,1)) for x in pieces)
