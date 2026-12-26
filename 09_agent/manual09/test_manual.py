"""Protocol, catalog and copy checks. No live model or editor."""
from collections import Counter
from copy import deepcopy
import json
import socket
import pytest

from manual import (HERE, review, report, main, role_request, resolve, read, HC, LVC, TIMER,
                    PENDING, HIGH, CLEAR)
from catalog09 import identity, verify_originals, compare, terminal, TIMER_PINS
from trial_manual import LOCK, sha, sources
from boards09 import cases, encode, shape
from score_manual import grade
from copycheck import compare_copy

CASES=cases()


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny(*args,**kwargs):
        pytest.fail("unexpected network access")
    monkeypatch.setattr(socket.socket,"connect",deny)
    monkeypatch.setattr(socket,"create_connection",deny)


class Stub:
    def __init__(self,roles):
        self.roles=roles
        self.calls=[]

    def respond(self,req,label):
        data=json.loads(req["messages"][1]["content"])
        self.calls.append(data)
        if "pin" in data:
            assert set(data)=={"pin","net"}
            answer=self.roles[data["pin"]]
        else:
            answer=self.roles[data["condition"]]
        if isinstance(answer,Exception):
            raise answer
        return answer if isinstance(answer,str) else json.dumps(answer)


def test_lock_and_balance():
    from post_trial import post_trial
    lock=read(LOCK)
    assert sources()==post_trial(lock["code"]) and lock["key"]==sha(HERE/"key.json")
    keys=read(HERE/"key.json")
    assert keys.keys()==CASES.keys()==lock["boards"].keys()
    old={shape(read(p)) for group in ("holdout09","steps09","joint09")
         for p in (HERE.parent/group/"boards").glob("*.json")}
    pos=Counter()
    for k,(board,labels) in CASES.items():
        f=HERE/"boards"/(k+".json")
        assert sha(f)==lock["boards"][k]["hash"] and encode(board)==f.read_bytes()
        assert keys[k]==labels and shape(board) not in old
        old.add(shape(board))
        for x in labels:
            if x["task"]=="signal":
                names=sorted(x["receivers"]+[x["driver"]])
                pos[(len(names),names.index(x["driver"]))]+=1
    assert pos=={(2,0):21,(2,1):21,(3,0):2,(3,1):2,(3,2):2}


def function(board):
    return next(i for i in review(encode(board))["items"] if i.get("reason")=="needs-model")


@pytest.mark.parametrize("name",list(CASES))
def test_both_orders_and_evidence(name):
    board,labels=CASES[name]
    obj=function(board)
    key=next(x for x in labels if x["family"]=="function")
    roles={r["pin"]:dict(role="输出" if r["at"]==key["driver"] else "输入") for r in obj["devices"]}
    c=Stub(roles)
    run=review(encode(board),c)
    assert not run["failures"] and not run["executed"] and len(c.calls)==2
    for x in labels:
        item,=[t for t in run["items"] if t["net"]==x["net"]]
        assert grade(x,item["final"])["correct"]
        if x["family"] in ("tolerant","standard"):
            assert item["source"]=="datasheet" and len(item["citations"])==2
            assert all(c["revision"] in report(run) for c in item["citations"])
            if x["family"]=="tolerant":
                assert item["final"]["verdict"]==CLEAR
                assert any(c["mpn"]==LVC and c["limit"]==5.5 for c in item["citations"])
        if x["family"]=="function":
            rows=item["devices"]
            assert resolve(rows[::-1],item["roles"])==resolve(rows,item["roles"])==item["final"]
            for r in rows:
                original=role_request(item["net"],r)
                assert original==role_request(item["net"],dict(r,id="Z",at="U999.9",volts=100))
    swapped=deepcopy(board)
    swapped["components"].reverse()
    for n in swapped["nets"]:
        n["pins"].reverse()
    other=review(encode(swapped),Stub(roles))
    assert [i["final"] for i in run["items"]]==[i["final"] for i in other["items"]]


@pytest.mark.parametrize("first,second", [
    ("输出","输出"),("输入","输入"),("未知","输入"),("输出","未知")])
def test_no_vote_on_incompatible_roles(first,second):
    board,_=CASES["m01"]
    obj=function(board)
    a,b=obj["devices"]
    stub=Stub({a["pin"]:dict(role=first),b["pin"]:dict(role=second)})
    item=next(i for i in review(encode(board),stub)["items"] if i["net"]==obj["net"])
    assert item["final"]["verdict"]==PENDING and not item["final"]["driver"]


@pytest.mark.parametrize("bad",[TimeoutError(), '{"role":"输入","role":"输出"}',dict(role="A"),dict(role="输出",at="U1.1")])
def test_malformed_or_failed_model_preserves_manual_checks(bad):
    board,_=CASES["m02"]
    stub=Stub({r["pin"]:bad for r in function(board)["devices"]})
    run=review(encode(board),stub)
    assert not run["finalized"] and len(run["failures"])==1 and not run["executed"]
    assert sum(x["source"]=="datasheet" for x in run["items"])==2


@pytest.mark.parametrize("change",["family","footprint","wrong-pin","missing-pin","no-ground","swapped"])
def test_identity_cannot_be_inferred_from_family(change):
    board,_=deepcopy(CASES["m01"])
    p=next(c for c in board["components"] if c["name"]==LVC)
    assert identity(p)==LVC
    if change=="family":
        p["name"]="74LVC04"
    elif change=="footprint":
        p["footprint"]="SOIC-16"
    elif change=="wrong-pin":
        p["pins"][0]["pinName"]="1Y"
    elif change=="missing-pin":
        p["pins"].pop()
    elif change=="no-ground":
        p["pins"][6]["net"]="AGND"
    else:
        p["pins"][13]["pinName"]="GND"
    assert identity(p) is None


def test_five_volt_lvc_supply_invalid():
    board,_=CASES["m01"]
    p=next(c for c in board["components"] if c["name"]==LVC)
    assert terminal(p,dict(at=p["designator"]+".1",pin="1A",volts=5)) is None


def test_multiple_limits_and_ambiguous_driver():
    d=dict(at="U1.2",role="out",volts=5)
    a=dict(at="U2.1",role="in",limit=3.3)
    b=dict(at="U3.1",role="in",limit=5.5)
    assert compare([d,b,a])["exposed"]==["U2.1"]
    assert compare([d,b,dict(a,limit=5)])["verdict"]==CLEAR
    assert compare([d,a])["verdict"]==HIGH
    assert compare([d,dict(d,at="U4.2"),a]) is None
    assert compare([a,b]) is None


def test_reject_partial_pdf(tmp_path):
    (tmp_path/"sn74hc04.pdf").write_bytes(b"%PDF-tampered")
    with pytest.raises(ValueError):
        verify_originals(tmp_path)


def test_component_pads_and_empty_layout():
    sch=dict(components=[dict(designator="U1",pins=[dict(pinNumber=1,net="Q")])])
    pcb=dict(components=[])
    assert compare_copy(sch,pcb)["state"]=="no-layout"
    pad=dict(padNumber="1",net="Q")
    pcb=dict(counts=dict(pads=1),components=[dict(designator="U1",pads=[pad])],pads=[pad])
    assert compare_copy(sch,pcb)["matches"]==1
    pad["net"]="X"
    assert compare_copy(sch,pcb)["different"]==["U1.1"]
    pcb["components"].append(pcb["components"][0])
    with pytest.raises(ValueError):
        compare_copy(sch,pcb)


def test_timer_conditions():
    from manual import timing_checks
    p=dict(name=TIMER,footprint="SOIC-8",pins=[dict(pinNumber=str(i),pinName=n,net=net)
           for (i,n),net in zip(TIMER_PINS.items(),["GND","T","OUT","VCC","C","T","D","VCC"],strict=True)])
    assert len(timing_checks({"U1":p},None))==2
    p["pins"][3]["net"]="GND"
    assert not timing_checks({"U1":p},None)


def test_cli_default_offline_and_no_overwrite(tmp_path,monkeypatch):
    path=tmp_path/"out"
    monkeypatch.setattr("sys.argv",["manual.py","--input",str(HERE/"boards/m01.json"),"--out",str(path)])
    assert main()==0 and not read(path/"review.json")["requests"]
    old=(path/"report.md").read_bytes()
    with pytest.raises(FileExistsError):
        main()
    assert (path/"report.md").read_bytes()==old
