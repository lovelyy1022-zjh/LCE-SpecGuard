import copy
from pathlib import Path
import pytest
from simulator import HERE,pack,read,digest,simulate,ok,check
from switches import generate
import eagle_spice as eagle
from trial_spice import code,fingerprint
from native_spice import route,separation,select_part


def test_frozen_policy():
    frozen=read(HERE/"freeze.json")
    s=read(HERE/"results.json")
    assert code()==frozen["code"]
    assert digest(pack(frozen))==s["seal"]["freeze"]
    assert s["synthetic"]["n"]==frozen["banks"]==60
    assert s["real"]["n"]==frozen["real"]==58
    assert s["real"]["sites"]+s["synthetic"]["sites"]==frozen["sites"]
    assert s["layout"]["strict"]+s["shared"]["strict"]==s["real"]["strict"]
    assert s["shared"]["strict"]==0
    prior={x["repo"].lower() for x in read(HERE.parent/"analog09/boards.json")}
    new={x["repo"].lower() for x in read(HERE/"boards.json")}
    assert len(new)==5 and not prior.intersection(new)


def test_switch_truth_is_separate():
    banks=list(generate())
    assert len(banks)==60
    for name,b,key in banks:
        assert set(key["sites"])=={n for n in b if b[n]!=key["original"][n]}
        assert all(set(stage)=={"v","r","c","gate","mos","anode","shunt","locked"} for stage in b.values())


@pytest.mark.parametrize("bad",[float("nan"),float("inf"),-15,"10k\n.end"])
def test_no_freeform_spice(bad):
    with pytest.raises(ValueError):
        simulate(3.3,bad,1e-10)


def test_probe_limits():
    y=dict(high=3.2,low=.05,recover=3.1,supply=-.001)
    assert ok(y,3.3)
    for k,v in dict(high=1,low=1,recover=.6,supply=-.3).items():
        assert not ok(dict(y,**{k:v}),3.3)


def sample():
    return dict(sch=b'''<eagle><schematic><libraries><library name="p"><devicesets>
    <deviceset name="x"><devices><device name="q" package="pkg"><connects>
    <connect pin="a" pad="1"/><connect pin="b" pad="2"/></connects></device></devices></deviceset>
    </devicesets></library></libraries><parts><part name="R1" library="p" deviceset="x" device="q" value="1K"/>
    </parts><nets><net name="A"><pinref part="R1" pin="a"/></net><net name="B"><pinref part="R1" pin="b"/></net>
    </nets></schematic></eagle>''',brd=b'''<eagle><board><elements><element name="R1" package="pkg" value="1K" x="3"/>
    </elements><signals><signal name="A"><contactref element="R1" pad="1"/>
    <wire x1="0" y1="0" x2="2" y2="0" width="0.2" layer="1"/></signal>
    <signal name="B"><contactref element="R1" pad="2"/></signal></signals></board></eagle>''')


def test_drift_and_contact_reconstruction(tmp_path):
    b=sample()
    bad=dict(b,brd=b["brd"].replace(b'1K',b'3K').replace(b'<contactref element="R1" pad="1"/>',b''))
    output=tmp_path/"result"
    r=eagle.repair(bad,output)
    assert set(r["findings"])=={"open:R1.1","value:R1"}
    assert fingerprint(eagle.read_pair(output))==fingerprint(b)
    with pytest.raises(ValueError,match="exists"):
        eagle.repair(bad,output)


def test_missing_placement_is_not_guessed():
    b=sample()
    b["brd"]=b["brd"].replace(b'<element name="R1"',b'<unknown name="R1"')
    report,after=eagle.plan(b)
    assert "missing:R1" in report["findings"] and after==b


def test_compare_detects_geometry():
    b=sample()
    assert fingerprint(b)!=fingerprint(dict(b,brd=b["brd"].replace(b'x="3"',b'x="4"')))


def test_failed_postcheck_not_published(monkeypatch,tmp_path):
    b=sample()
    bad=dict(b,brd=b["brd"].replace(b'1K',b'3K'))
    monkeypatch.setattr(eagle,"plan",lambda data:({},bad))
    with pytest.raises(ValueError,match="unresolved"):
        eagle.repair(b,tmp_path/"out")
    assert not (tmp_path/"out").exists()


def test_route_obstacles_and_scope():
    assert separation((0,0),(20,20),(0,20),(20,0))==0
    board=dict(lines=[dict(startX=a,endX=b,startY=y,endY=y,layer=1,net="N",lineWidth=10,primitiveId=i)
                      for a,b,y,i in [(0,10,0,"A"),(110,120,20,"B")]],
               pads=[dict(net="N",x=x,y=y,layer=1) for x,y in [(0,0),(120,20)]],vias=[])
    drc=dict(detailed=dict(violations=[dict(errorType="No Connection",obj1Type="Track",obj1=i) for i in "AB"]))
    board["lines"].append(dict(startX=55,startY=-50,endX=55,endY=100,layer=1,net="other",lineWidth=10,primitiveId="C"))
    with pytest.raises(ValueError,match="no clear"):
        route(board,drc)
    board["lines"][-1].update(startX=500,endX=500)
    plan=route(board,drc)
    assert len(plan["segments"])==2
    board["vias"].append(dict(net="N"))
    with pytest.raises(ValueError,match="complex net"):
        route(board,drc)


def test_editor_acceptance_evidence():
    r=read(HERE/"native.json")
    assert r["originalUnchanged"] and r["reopened"] and r["geometryRestored"]
    assert r["openDRC"]>0 and r["routeDRC"][0]>0 and r["rollbacks"]==1 and r["finalDRC"]==0
    assert not r["ercPassed"] and not r["releaseReady"]
