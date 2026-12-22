import json
import socket
from copy import deepcopy
from pathlib import Path

import pytest

from agent import ROOT, Review, Manufacturer, legacy, render, filter_request, write_run
from materials import FAMILY, FH, PRIVATE, SAMSUNG
from run import reconstruct

MIXED = (ROOT / "filter09/two_returns.json").read_bytes()
CLEAN = (ROOT / "frozen/case1_clean_mcu/input.json").read_bytes()
BAD = (ROOT / "frozen/case2_injected/input.json").read_bytes()
LOW, HIGH = "CL10A106MQ8NNNC", "CL10A106KP8NNNC"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny(*a, **kw):
        raise AssertionError("network")
    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket, "create_connection", deny)


class Stub:
    mode = "offline-double"

    def __init__(self, first, second=None, rating="RATING_UNKNOWN"):
        self.first, self.second, self.rating = first, second, rating

    def respond(self, req, label):
        props = req["format"]["properties"]
        if "at1" in props:
            obj = self.second if label.endswith("_reanswer") else self.first
            if isinstance(obj, Exception):
                raise obj
            return json.dumps(obj)
        if "item1" in props:
            answers = {}
            for i, k in enumerate(props):
                at, cite, _ = props[k]["enum"][i*4].split("@")
                answers[k] = "@".join([at, cite, self.rating])
            return json.dumps(answers)
        return json.dumps({k: v.get("enum", ["decline"])[-1] for k,v in props.items()})


OK = dict(at1="U1.1", count1="1+", verdict1="BYPASS_PRESENT",
          at2="U2.1", count2="0", verdict2="missing_input_capacitor")
WRONG = dict(OK, count2="1+", verdict2="BYPASS_PRESENT")


@pytest.mark.parametrize("first,second,n", [(OK, None, 1), (WRONG, OK, 2), (dict(OK, at1="J7.1"), OK, 2)])
def test_integrated(first, second, n):
    result = Review(MIXED, Stub(first, second)).review()
    assert result["finalized"] and not result["executed"]
    assert [(f["net"],f["evidence"]) for f in result["findings"]] == [("FEED","U2.1")]
    requests = [x for x in result["requests"] if "at1" in x["request"]["format"]["properties"]]
    assert len(requests) == n and not result["proposals"]
    assert "U2.1" in render(result)
    for r in requests:
        text = r["request"]["messages"][1]["content"]
        assert not any(s in text for s in ("matched","state","wrong","trueInput","inputKey","answer","verdict"))
    if n == 2:
        assert "pins" in json.loads(requests[-1]["request"]["messages"][1]["content"])


@pytest.mark.parametrize("again", [WRONG, dict(OK,at1="U2.1"), {}, TimeoutError("test")])
def test_bad_recheck(again):
    result = Review(MIXED, Stub(WRONG, again)).review()
    assert not result["findings"] and not result["proposals"]
    assert any(p["at"] == "U2.1" for p in result["pending"])
    assert len([x for x in result["requests"] if "at1" in x["request"]["format"]["properties"]]) == 2


def test_projection_block():
    obj = json.loads(MIXED.replace(b"LOCAL", b"answer"))
    r = Review(json.dumps(obj).encode(), Stub(OK)).review()
    assert not r["finalized"]
    assert not any("at1" in x["request"]["format"]["properties"] for x in r["requests"])


@pytest.mark.parametrize("part,expected", [(LOW,6.3),(HIGH,10.0),(FH,None),(HIGH[:-1],None)])
@pytest.mark.skipif(not all((PRIVATE/p).exists() for p in ("samsung.html","samsung_low.html","fh.pdf")), reason="local manufacturer files required")
def test_library(part, expected):
    r = Manufacturer().lookup(dict(name=part))
    assert r["valueV"] == expected and r["manufacturerVerified"] == (expected is not None)


@pytest.mark.parametrize("field,value", [("manufacturer","wrong"),("manufacturerPart",LOW),
                                          ("lcsc","C99231"),("value","100nF"),("footprint","C0402")])
def test_reject_conflict(field,value):
    assert Manufacturer().lookup({"name":HIGH,field:value})["status"] == "conflict"


@pytest.mark.skipif(not all((PRIVATE/p).exists() for p in ("samsung.html","samsung_low.html","fh.pdf")), reason="local manufacturer files required")
def test_tamper(tmp_path):
    file = SAMSUNG[HIGH][0]
    assert Manufacturer(tmp_path).lookup(dict(name=HIGH))["status"] == "unavailable"
    (tmp_path/file).write_bytes((PRIVATE/file).read_bytes().replace(b"10.0Vdc",b"90.0Vdc"))
    assert Manufacturer(tmp_path).lookup(dict(name=HIGH))["status"] == "tampered"


@pytest.mark.parametrize("part,rating", [(HIGH,"RATING_SUFFICIENT"),(LOW,"LOW_RATING"),(FH,"RATING_UNKNOWN")])
@pytest.mark.skipif(not all((PRIVATE/p).exists() for p in ("samsung.html","samsung_low.html","fh.pdf")), reason="local manufacturer files required")
def test_end_to_end_rating(part,rating):
    data = CLEAN.replace(HIGH.encode(),part.encode())
    obj = dict(at1="U1.3", count1="1+", verdict1="BYPASS_PRESENT")
    r = Review(data, Stub(obj,rating=rating)).review()
    x = r["ratings"]["VBUS"]
    assert x["items"][0]["screen"] == rating
    assert x["final"]["C1.1"] == ("pending" if part==FH else rating)
    assert bool([f for f in r["findings"] if f["category"]=="insufficient_voltage_derating"]) == (part==LOW)
    assert all("sourcePath" not in str(q["request"]) and "http" not in str(q["request"]) for q in r["requests"])


@pytest.mark.skipif(not (PRIVATE/"fh.pdf").exists(), reason="local manufacturer file required")
def test_old_bad():
    answer = dict(OK, at1="U1.3", at2="U4.14", count2="1+", verdict2="BYPASS_PRESENT")
    r = Review(BAD, Stub(answer,rating="RATING_SUFFICIENT")).review()
    rec = r["ratings"]["VBUS"]
    assert rec["triggered"] and rec["final"]["C1.1"] == "conflict"
    assert rec["items"][0]["source"]["status"] == "family-only"


def test_replay_tamper(tmp_path):
    client = Stub(WRONG, OK)
    client.mode = "local-single"
    r = Review(MIXED, client).review()
    write_run(tmp_path, r)
    def dump(path,req,label,raw):
        path.write_text(json.dumps(dict(request=req,label=label,status=200,raw=json.dumps(raw))))
    dump(tmp_path/"001_identity.json",None,"identity",dict(models=[
        dict(name=legacy.EXPECTED_MODEL,digest=legacy.EXPECTED_DIGEST)]))
    for i, row in enumerate(r["requests"],2):
        path = tmp_path/f"{i:03d}_{row['label']}.json"
        dump(path,row["request"],row["label"],dict(model=legacy.EXPECTED_MODEL,done=True,
             done_reason="stop",message=dict(content=row["raw"])))
    assert reconstruct(MIXED,tmp_path) == r
    path.write_text(path.read_text().replace("system","tampered"))
    with pytest.raises(ValueError):
        reconstruct(MIXED,tmp_path)
