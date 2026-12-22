from copy import deepcopy
from pathlib import Path
import pytest
import xml.etree.ElementTree as ET
from recover import HERE,read,digest,electrical,load_envelope
from residual import pose,move,centers
from native_site import find_site
from model_lab import TIMES,scope_values,match,card
from planes import width_for,impedance,route,verify,fixture
from intent import persist


def test_rotations_and_shift():
    a=ET.fromstring('<instance part="R1" rot="R90" x="4.002" y="-4"><attribute x="4.003" y="-3"/></instance>')
    assert pose((-1,0),a,(0,0))==(0,-1)
    out=move(a,(5.1,1.3),"R2")
    assert out.get("part")=="R2" and out[0].get("x")=="5.101" and out[0].get("y")=="2.3"
    assert a.get("part")=="R1" and a[0].get("x")=="4.003"
    assert centers({1:a,3:out},2)=={(4.551,-1.35)}


def test_localization_needs_both_domains():
    sch=dict(components=[],wires=[dict(line=[10,20,50,20],net="X")])
    board=dict(components=[],pads=[],vias=[],lines=[])
    assert not find_site(sch,board)["candidates"]


def test_peers_do_not_flatten_normal_values():
    def array(v):
        return {"R"+str(i):dict(kind="R",device="R",pkg="0603",value="220" if i!=3 else v,
                     nodes=["CH"+str(i),"N$"+str(i)]) for i in range(6)}
    assert not electrical(array("330"),dict(weak=[]))[0]
    assert electrical(array("22000"),dict(weak=[]))[0]=={"common:R3":("both","R3","220")}
    ambiguous=array("22000")
    ambiguous["R1"]["value"]=ambiguous["R2"]["value"]="22000"
    assert not electrical(ambiguous,dict(weak=[]))[0]


def test_supply_and_return_must_match():
    assert load_envelope({"C1":dict(kind="C",nodes=["VCC","EN"],value="1uF")})=={}


def test_disk_rejection(tmp_path):
    with pytest.raises(ValueError):
        persist(tmp_path/"out",dict(sch=b"abc",brd=b"def"),lambda pair:False)
    assert not list(tmp_path.iterdir())


def test_bad_scope(tmp_path):
    csv=tmp_path/"trace.csv"
    csv.write_text("time_s,voltage_V\n0.002,3\n0.002,2\n")
    with pytest.raises(ValueError):
        scope_values(csv)
    csv.write_text("time_s,voltage_V\n0.001,3\n0.003,2\n")
    with pytest.raises(ValueError):
        scope_values(csv)
    csv.write_text("time_s,voltage_V\n"+"".join(f"{t},3.0\n" for t in TIMES))
    assert scope_values(csv)==[3.0]*len(TIMES)
    assert not match([1,2],{10:[1,2],20:[1,2]})["resolved"]


def test_model_digest(tmp_path):
    import zipfile
    with zipfile.ZipFile(tmp_path/"SBVM783.zip","w") as z:
        z.writestr("TPS7A0533P_TRANS.lib",".control")
    with pytest.raises(ValueError,match="unverified model"):
        card(tmp_path,"SBVM783")


def test_planes():
    board=fixture(0)
    board["signals"]={"a":[[2,5,1],[44,5,1]]}
    plan=route(board)
    assert plan and verify(board,plan)
    plan["paths"]["a"].pop(2)
    assert not verify(board,plan)
    board["planes"]["2-GND"].pop()
    with pytest.raises(ValueError):
        route(board)


def test_no_return():
    b=fixture(1)
    b.update(signals={"s":[[2,3,1],[44,31,4]]},bypass=[],keepouts=[])
    assert route(b) is None
    with pytest.raises(ValueError):
        width_for(500)
    assert abs(impedance(width_for(50))-50)<1


def test_frozen_inputs():
    seal=read(HERE/"freeze.json")
    scores=read(HERE/"results.json")
    assert scores["seal"]==seal
    for name,h in seal["code"].items():
        assert digest((HERE/name).read_bytes().replace(b"\r\n",b"\n"))==h
    previous={b["repo"].lower() for f in ("analog09","spice09","intent09","power09")
              for b in read(HERE.parent/f/"boards.json")}
    new=read(HERE/"boards.json")
    assert len(new)==len({b["repo"] for b in new})==6
    assert not previous & {b["repo"].lower() for b in new}
    extra={b["repo"].lower() for b in read(HERE/"confirm_boards.json")}
    assert len(extra)==3 and not extra & (previous|{b["repo"].lower() for b in new})
    for arm in ("baseline","candidate"):
        for field in ("n","fixed","points","located","cleanWrites"):
            assert sum(d[field] for d in scores[arm]["group"].values())==scores[arm]["all"][field]
        assert scores[arm]["all"]["n"]==seal["count"]


def test_daily_refuses_unverified_channel_value(monkeypatch,tmp_path):
    import safe_review
    pair=dict(sch=b"<eagle/>",brd=b"<eagle/>")
    monkeypatch.setattr(safe_review,"audit",lambda *args:(
        dict(findings={"common:R1":["both","R1","220"]},basis={"R1":"numbered peers"},written=False),pair))
    result=safe_review.review(pair,(),tmp_path/"test")
    assert result["manual"] and not result["written"] and not list(tmp_path.iterdir())


def test_recovery_default_vs_ambiguous():
    from safe_review import anomalies
    from recover import parse_pair
    pair=dict(sch=b"<eagle/>",brd=b'<eagle><signals><signal><wire/><contactref/></signal></signals></eagle>')
    assert anomalies(parse_pair(pair))=={"single-contact trace":1}


def test_native_and_model_reports():
    n=read(HERE/"site.json")
    assert n["match"] and not n["written"] and not n["valueRecovered"]
    lab=read(HERE/"lab.json")
    assert len(lab)==4
    for k in ("SBVM783","SNOM483"):
        assert lab[k]["synthetic27mA"]["nearestmA"]==30 and lab[k]["preV"]>lab[k]["minimumV"]
    for k in ("SNOM268","SBOMAM9"):
        assert 1.48<lab[k]["lateV"]<1.52
    route_report=read(HERE/"routes.json")
    assert route_report["complete"]==sum(r["complete"] for r in route_report["runs"])
