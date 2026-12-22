from pathlib import Path
import runpy
import pytest
import functional
import modules
from functional import review
from slots import reference, alternatives
trial = runpy.run_path(str(Path(__file__).with_name("trial.py")))
motifs, compare_site = trial["motifs"], trial["compare_site"]
from recover import persist


def part(k, *nodes):
    return dict(kind=k, nodes=nodes, groups=[], device="generic", pkg="0603", value="1k")


def test_motif_and_role():
    info = dict(R1=part("R","3.3V","SDA"),R2=part("R","5V","SCL"),R3=part("R","GND","EN"),
                C1=part("C","GND","3.3V"),C2=part("C","EN","GND"))
    shape = motifs(info)
    assert not shape["R1"]["unique"] and not shape["R2"]["unique"]
    assert shape["C1"]["isolated"] and shape["C2"]["role"] == "RC shunt"
    assert modules.classify(info)["R3"] == "pull-down"
    assert modules.role("R", ["SCL", "3.3V"], info) == "bus pull"
    assert modules.role("R", ["EN", "GND"], dict(U1=dict(part("", "EN"), groups=[{"FB":"EN"}]))) == "feedback"


def test_internal_gap_vs_provisional():
    assert reference("R", {"R1","R3"}) == ("R2","gap")
    assert reference("R", {"R1","R2"}) == ("R3","provisional")
    assert reference("C", {"C2"})[1] == "provisional"
    assert reference("R", {"R1","R4"})[0] is None


def test_no_interpolation_or_partial_credit():
    ends = {(3,4):{"A"}, (3,6):{"B"}}
    assert len(list(alternatives(ends, [(-1,0),(1,0)]))) == 2
    assert not list(alternatives(ends, [(-1,0),(1.01,0)]))
    site = dict(sch=[8,3], brd=[3,5], package="0603", nets=["A","B"], kind="R")
    target = dict(site, value=4700)
    slot = dict(site, test=dict(trials=[dict(value=4700,passed=True)]),proposal=False)
    assert compare_site(target,[slot])["passing"]
    assert not compare_site(target,[dict(slot,brd=None)])["anchor"]
    assert not compare_site(target,[slot,slot])["unambiguous"]
    assert not compare_site(dict(target,value=1000),[slot])["passing"]


def test_counterfactual_and_limits(monkeypatch):
    monkeypatch.setattr(modules, "transient", lambda cs,ma,ns: 60 if not cs else 15)
    report = modules.compare("C", ["3.3V","GND"], {}, ["1uF"])
    assert report["open"] == 60 and len(report["trials"]) == 4
    assert not modules.compare("R", ["9V","SDA"], {}, [])["supported"]
    assert not modules.compare("C", ["A","B"], {}, [])["trials"]


def test_rejected_disk_output_and_existing_dest(tmp_path):
    dest = tmp_path/"out"
    with pytest.raises(ValueError):
        persist(dest, dict(sch=b"abc",brd=b"def"), lambda _:False)
    assert not list(tmp_path.iterdir())
    dest.mkdir()
    (dest/"unrelated").write_bytes(b"keep")
    with pytest.raises(ValueError):
        persist(dest, dict(sch=b"abc",brd=b"def"), lambda _:True)
    assert (dest/"unrelated").read_bytes() == b"keep"


def test_cycle_and_limit(monkeypatch, tmp_path):
    data = dict(sch=b"<eagle/>",brd=b"<eagle/>")
    issue = {"value:R1":("value","R1","100")}
    monkeypatch.setattr(functional, "scan", lambda d,c:dict(issues=issue, repairs=issue,phase="test"))
    monkeypatch.setattr(functional, "apply", lambda d,ops:None)
    dest = tmp_path/"out"
    assert review(data, (), dest, limit=0)["stop"] == "limit"
    assert review(data, (), dest)["stop"] == "cycle"
    assert not dest.exists()
