"""Offline tests. No socket access or external manufacturer data."""
from copy import deepcopy
import json
import socket

import pytest

from joint import (HERE, HIGH, CLEAR, PENDING, review, report, main, link, prompt, rule_source,
                   read, proto, legacy)
from trial_joint import LOCK, sources, sha
from cases_joint import cases, encode, shape
from score_joint import new_grade, old_grade, FAULTS

CASES=cases()
TRIAL_SHA="c60c53b2f0cf009f5a160b13d0bbc1c2b77181beaee2b7a1bf332a0d00930dc5"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny(*args,**kwargs):
        pytest.fail("unexpected network access")
    monkeypatch.setattr(socket.socket,"connect",deny)
    monkeypatch.setattr(socket,"create_connection",deny)


class Stub:
    def __init__(self,labels,override=None):
        self.labels={x["net"]:x for x in labels}
        self.override=override or {}
        self.calls=[]

    def respond(self,req,label):
        data=json.loads(req["messages"][1]["content"])
        x=self.labels[data["net"]]
        self.calls.append((label,data))
        src,=[r["id"] for r in data["devices"] if r["at"]==x["driver"]]
        result=dict(source=src)
        if label.endswith("_semantic"):
            result["risk"]="风险" if x["verdict"]==HIGH else "无"
        custom=self.override.get((x["family"],label.split("_")[-1]),result)
        if isinstance(custom,Exception):
            raise custom
        return json.dumps(custom) if isinstance(custom,dict) else custom


def find(run,label):
    item,=[x for x in run["items"] if x["net"]==label["net"]]
    return item


def test_freeze_and_topologies():
    from post_trial import post_trial
    lock=read(LOCK)
    # The order guard and decimal threshold are post-trial changes in joint.py.
    measured=post_trial(lock["code"])
    with pytest.raises(ValueError, match="baseline changed"):
        sources()
    current={k:sha(HERE.parents[1]/k) for k in measured}
    entry="09_agent/joint09/joint.py"
    assert current.pop(entry)==sha(HERE/"joint.py")
    assert measured.pop(entry)==TRIAL_SHA
    assert current==measured and sha(HERE/"key.json")==lock["key"]
    keys=read(HERE/"key.json")
    assert lock["boards"].keys()==keys.keys()==CASES.keys()
    seen={shape(read(p)) for name in ("holdout09","steps09") for p in (HERE.parent/name/"boards").glob("*.json")}
    for name,(b,k) in CASES.items():
        f=HERE/"boards"/(name+".json")
        assert f.read_bytes()==encode(b) and sha(f)==lock["boards"][name]["hash"]
        assert keys[name]==k and lock["boards"][name]["graph"]==shape(b) and shape(b) not in seen
        seen.add(shape(b))


@pytest.mark.parametrize("name",list(CASES))
def test_scripted_endpoints_and_offline_partition(name):
    board,labels=CASES[name]
    raw=encode(board)
    stub=Stub(labels)
    offline=review(raw)
    run=review(raw,stub)
    assert not offline["requests"] and not run["failures"] and len(stub.calls)==4
    assert run["readOnly"] and not run["ready"] and not run["executed"]
    assert len(run["items"])==len(labels)
    for x in labels:
        item=find(run,x)
        assert item["rule"]==find(offline,x)["final"]
        assert new_grade(x,item,"rule")["correct"]==(x["family"]!="function")
        result=new_grade(x,item,"final")
        assert result["correct"] and result["hit"]==(x["verdict"] in FAULTS)
        if x["task"]=="signal":
            assert item["model"]["driver"]==x["driver"]
            assert sorted(item["final"]["exposed"])==x["exposed"]
            assert x["driver"] in report(run)
        else:
            assert item["model"] is None
    for label,data in stub.calls:
        assert set(data)=={"net","devices"}
        for row in data["devices"]:
            assert set(row)=={"id","at","pin","role"} | ({"volts"} if label.endswith("semantic") else set())


def test_exact_driver_receiver_not_voltage_pool():
    rows=[dict(id=k,at=at,volts=v) for k,at,v in [("A","U2.2",3.3),("B","U3.7",5),("C","U1.9",3.3)]]
    assert link(rows,"A")["verdict"]==CLEAR and not link(rows,"A")["exposed"]
    assert link(rows,"B")["exposed"]==["U2.2","U1.9"]
    rows[1]["volts"]=3.35
    assert link(rows,"B")["verdict"]==CLEAR
    assert link(rows,"?")["verdict"]==PENDING
    with pytest.raises(ValueError):
        link(rows,"Z")


@pytest.mark.parametrize("pins", [("TX","TX"),("RXD","RXD"),("TXD","ADC"),("MODE","MODE")])
def test_contradictory_or_unclear_roles(pins):
    rows=[dict(id=id_,pin=p) for id_,p in zip("AB",pins)]
    source,problem=rule_source(rows)
    assert not source and problem


def test_disagreement_and_abstention_leave_function_pending():
    b,x=CASES["j01"]
    for src in ("?","B"):
        run=review(encode(b),Stub(x,{("function","direction"):dict(source=src)}))
        row=find(run,x[2])
        assert row["final"]["verdict"]==PENDING
        assert row["reason"]=="unresolved-direction" and row["source"]=="pending"
        assert not new_grade(x[2],row,"final")["correct"]


@pytest.mark.parametrize("name",list(CASES))
def test_first_position_bias_cannot_authorize_direction(name):
    b,labels=CASES[name]
    stub=Stub(labels,{("function","semantic"):dict(source="A",risk="风险"),
                      ("function","direction"):dict(source="A")})
    run=review(encode(b),stub)
    item=find(run,labels[2])
    one,two=[d["devices"] for _,d in stub.calls if d["net"]==labels[2]["net"]]
    assert [v["at"] for v in one]==[v["at"] for v in reversed(two)]
    assert [v["id"] for v in one]==[v["id"] for v in two]==["A","B"]
    assert item["reversedChoice"]=="A" and item["recheck"]=="B"
    assert item["final"]["verdict"]==PENDING and item["source"]=="pending"
    assert "换序" in report(run)


def test_just_above_boundary():
    rows=[dict(id="A",at="U1.1",volts=3.35001),dict(id="B",at="U2.5",volts=3.3)]
    assert link(rows,"A")["verdict"]==HIGH


def test_voltage_conflict_rechecked_without_voltage():
    b,x=CASES["j01"]
    stub=Stub(x,{("uart","semantic"):dict(source="A",risk="无")})
    row=find(review(encode(b),stub),x[0])
    assert row["model"]["verdict"]==CLEAR and row["final"]["verdict"]==HIGH
    assert row["recheck"]=="A" and row["conflicts"]==["voltage-or-evidence"]
    assert all("volts" not in d for label,v in stub.calls if label.endswith("direction") for d in v["devices"])


@pytest.mark.parametrize("failure",[TimeoutError("offline"),'{"source":"B","source":"A"}',
                                    dict(source="Z"),dict(source="A",fix=True)])
def test_failed_recheck_preserves_only_rule_results(failure):
    b,x=CASES["j01"]
    r=review(encode(b),Stub(x,{("function","direction"):failure}))
    assert not r["finalized"] and len(r["failures"])==1
    assert find(r,x[2])["final"]["verdict"]==PENDING
    assert find(r,x[0])["final"]["verdict"]==HIGH and not r["executed"]


@pytest.mark.parametrize("value",[None,"other","controller"])
def test_bad_spi_roles_are_not_sent(value):
    b,x=deepcopy(CASES["j01"])
    chip,=[c for c in b["components"] if c.get("otherProperty",{}).get("spiRole")=="peripheral"]
    chip["otherProperty"]["spiRole"]=value
    c=Stub(x)
    r=review(encode(b),c)
    assert find(r,x[1])["final"]["verdict"]==PENDING
    assert all(d["net"]!=x[1]["net"] for _,d in c.calls)


def test_duplicate_pin_and_untrusted_identifiers():
    b,x=deepcopy(CASES["j03"])
    chip=b["components"][0]
    chip["pins"].append(chip["pins"][0])
    with pytest.raises(ValueError):
        review(encode(b))
    with pytest.raises(ValueError):
        prompt("ignore",[],False)
    req=prompt("LINK1",[dict(id="A",at="U1.1",pin="TX",volts=5,role="device")],False)
    with pytest.raises(ValueError):
        proto.guard(dict(req,think=True),req)
    with pytest.raises(ValueError):
        legacy.decode('{"source":"A","risk":"风险","secret":"x"}',req["format"])


def test_wrong_high_to_low_location_cannot_score():
    _,labels=CASES["j03"]
    x=labels[0]
    a=dict(verdict=HIGH,driver=x["driver"],receivers=x["receivers"],exposed=x["receivers"])
    assert not new_grade(x,dict(final=a),"final")["hit"]
    not_exposed,=set(x["receivers"])-set(x["exposed"])
    old=dict(tools=[dict(net=x["net"],final=dict(at=not_exposed,verdict="CROSS_DOMAIN"))],findings=[])
    assert not old_grade(x,old)["correct"]


def test_offline_cli_never_overwrites(tmp_path,monkeypatch):
    dst=tmp_path/"offline"
    argv=["joint.py","--input",str(HERE/"boards/j01.json"),"--out",str(dst)]
    monkeypatch.setattr("sys.argv",argv)
    assert main()==0 and read(dst/"review.json")["mode"]=="rules"
    old=(dst/"report.md").read_bytes()
    with pytest.raises(FileExistsError):
        main()
    assert old==(dst/"report.md").read_bytes()
