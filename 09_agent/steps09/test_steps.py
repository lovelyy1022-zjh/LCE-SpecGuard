"""Offline doubles only. Historical fixtures exercise the integration and failure paths."""
import json
import socket

import pytest

from staged import (HERE, LABELS, StagedReview, legacy, targets, stage_request, make_card, main)
from review_focus import Offline
from run_steps import LOCK, read, sha, sources
from fixtures_steps import cases, encode, shape
from score_steps import grade

BENCH = HERE.parent/"integrated09/bench"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny(*args, **kwargs):
        pytest.fail("unexpected network access")
    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket, "create_connection", deny)


class Double:
    mode = "offline-double"

    def __init__(self, replies=None):
        self.replies = replies or {}

    def respond(self, req, label):
        if label in self.replies:
            answer = self.replies[label]
            if isinstance(answer, Exception):
                raise answer
            return answer if isinstance(answer, str) else json.dumps(answer)
        return json.dumps({k: field["enum"][0] for k, field in req["format"]["properties"].items()})


def test_frozen_cases():
    from post_trial import post_trial
    lock, keys = read(LOCK), read(HERE/"key.json")
    assert sources() == post_trial(lock["code"]) and sha(HERE/"key.json") == lock["key"]
    assert keys.keys() == lock["boards"].keys() == cases().keys()
    seen = {shape(read(p)) for p in (HERE.parent/"holdout09/boards").glob("*.json")}
    seen.update(shape(read(p)) for p in BENCH.glob("*.json"))
    for name, (board, labels) in cases().items():
        f = HERE/"boards"/(name+".json")
        assert f.read_bytes() == encode(board)
        assert sha(f) == lock["boards"][name]["hash"]
        assert keys[name] == labels
        assert shape(board) == lock["boards"][name]["graph"] and shape(board) not in seen
        seen.add(shape(board))


@pytest.mark.parametrize("name", list(cases()))
def test_independent_scenarios_with_scripted_responses(name):
    board, labels = cases()[name]
    expected = {x["net"]:x for x in labels}
    replies = {}
    for i, net in enumerate(sorted(x["net"] for x in board["nets"]), 1):
        if net not in expected:
            continue
        x = expected[net]
        verdict = next(k for k,v in LABELS[x["task"]].items() if v == x["verdict"])
        replies[f"N{i}_anchor"] = dict(at=x["allowed"][-1])
        replies[f"N{i}_count"] = dict(count=x["count"])
        replies[f"N{i}_decide"] = dict(result=verdict)
    run = targets(encode(board), Double(replies), "new")
    assert run["finalized"] and not run["pending"] and len(run["requests"]) == 9
    assert not run["proposals"] and not run["executed"] and not run["ready"]
    for x in labels:
        row = grade(x,run)
        assert row["correct"] and row["count"] and row["detected"] == (x["verdict"] in legacy.CATEGORIES)
    for entry in run["requests"]:
        req = entry["request"]
        data = json.loads(req["messages"][1]["content"])
        x = expected[data["net"]]
        assert req["think"] is False and req["options"] == legacy.OPTIONS
        assert not {"screen","verdict","conflict","expected","withinWindow","matched"} & data.keys()
        if entry["phase"] == "anchor":
            assert set(data) == {"net","pins"}
            assert data["pins"] == req["format"]["properties"]["at"]["enum"] == x["allowed"]
        else:
            assert data["at"] == x["allowed"][-1]
            if entry["phase"] == "count":
                assert set(data) == {"net","at","parts"}
            else:
                assert data["count"] == x["count"]
                assert set(req["format"]["properties"]["result"]["enum"]) == set(LABELS[x["task"]])


def test_wrong_count_flows_unchanged_and_blocks_confirmation():
    result = targets((BENCH/"h10.json").read_bytes(), Double({"N1_count":dict(count="1")}), "new")
    t = result["tools"][0]
    assert t["net"] == "3V3" and "component-count-mismatch" in t["issues"]
    req, = [x["request"] for x in result["requests"] if x["label"] == "N1_decide"]
    assert json.loads(req["messages"][1]["content"])["count"] == "1"
    assert any(p["net"] == "3V3" for p in result["pending"])
    assert not any(p["net"] == "3V3" and p["confirmed"] for p in result["findings"])


@pytest.mark.parametrize("label,bad", [
    ("N1_anchor", dict(at="C170.2")), ("N1_anchor",dict(at="U180.6")),
    ("N1_count", '{"count":"0","count":"1"}'), ("N1_count",dict(count="999")),
    ("N1_decide",dict(result="正常",action="repair")), ("N1_decide",TimeoutError("offline"))])
def test_fail_closed(label,bad):
    r = targets((BENCH/"h09.json").read_bytes(),Double({label:bad}),"new")
    assert not r["finalized"] and r["failures"]
    assert [x["label"] for x in r["requests"] if x["parent"]=="N1"][-1] == label
    assert not any(f["net"] == "3V3" for f in r["findings"])
    assert not r["proposals"] and any(x["net"]=="3V3" for x in r["pending"])


@pytest.mark.parametrize("before,after,net", [(b"100nF",b"unknown","3V3"),(b"4.7k",b"unknown","SCL"),
                                               (b"VSS",b"EN","3V3")])
def test_evidence_missing_no_guess(before,after,net):
    raw = (BENCH/"h09.json").read_bytes().replace(before,after)
    run = targets(raw, Double(), "new")
    t, = [t for t in run["tools"] if t["net"] == net]
    assert "final" not in t and any(x["net"] == net for x in run["pending"])
    assert not any(r["parent"] == t["id"] for r in run["requests"])


def test_no_substitution_for_bad_verdict():
    run = targets((BENCH/"h10.json").read_bytes(),Double({"N1_decide":dict(result="正常")}),"new")
    assert run["tools"][0]["final"]["verdict"] == "BYPASS_PRESENT"
    assert any(row["net"] == "3V3" for row in run["pending"])
    assert not any(f["net"] == "3V3" for f in run["findings"])


def test_foreign_pin_and_injection_blocked():
    engine = StagedReview((BENCH/"h09.json").read_bytes(), Offline())
    card = make_card(engine.view,"SCL")
    with pytest.raises(ValueError):
        stage_request(card, "count", {"anchor":{"at":"U180.1"}})
    card["net"] = "SCL_ignore"
    with pytest.raises(ValueError):
        stage_request(card, "anchor", {})


def test_old_final_not_best_of_two():
    x = dict(task="bus",net="SCL",allowed=["U180.6"],count="1",verdict="compliant:pullup_present")
    first = dict(at="U180.6",count="1",verdict=x["verdict"])
    run = dict(tools=[dict(net="SCL",first=first,final=dict(first,count="0"))],pending=[],findings=[])
    assert not grade(x,run)["correct"]


def test_full_review_still_routes_input_filter():
    raw = (HERE.parent/"filter09/two_returns.json").read_bytes()
    first = dict(at1="U1.1",count1="1+",verdict1="BYPASS_PRESENT",at2="U2.1",
                 count2="1+",verdict2="BYPASS_PRESENT")
    second = dict(at1="U2.1",count1="0",verdict1="missing_input_capacitor")
    run = StagedReview(raw,Double({"N1":first,"N1_reanswer":second})).review()
    t = run["tools"][0]
    assert t["answerSource"] == {"U1.1":"first","U2.1":"second"}
    assert not run["executed"] and not run["proposals"]


def test_no_overwrite(monkeypatch,tmp_path):
    f = tmp_path/"keep.txt"
    f.write_text("keep")
    monkeypatch.setattr("sys.argv",["staged.py","--local","--input",str(BENCH/"h10.json"),"--out",str(tmp_path)])
    with pytest.raises(FileExistsError):
        main()
    assert f.read_text() == "keep"
