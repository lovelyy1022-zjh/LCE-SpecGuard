"""Public benchmark checks. No model, archive, manufacturer data or network required."""
import copy
import hashlib

import pytest

from build import make_cases, encode
from summary import HERE, sha, read, validate_public, stats, summarize, board_interval
from audit import classify


def topology(data):
    # Strip values, pin names, pin numbers, net names, reference numbers and NC pins.
    # A different signature rules out an identical component/net incidence graph.
    edges = {"net:"+n["net"]:[] for n in data["nets"]}
    colors = {k:"net" for k in edges}
    for comp in data["components"]:
        ref = comp["designator"]
        colors[ref] = ref[0]
        edges[ref] = ["net:"+p["net"] for p in comp["pins"] if p["net"]]
        for net in edges[ref]:
            edges[net].append(ref)
    for _ in range(6):
        colors = {k:hashlib.sha256(encode((colors[k],sorted(colors[n] for n in v)))).hexdigest()
                  for k,v in edges.items()}
    return tuple(sorted(colors.values()))


def test_frozen_inputs_and_code():
    from post_trial import post_trial
    lock = read(HERE/"freeze.json")
    keys = read(HERE/"key.json")
    assert sha(HERE/"key.json") == lock["key"]
    assert sha(HERE/"build.py") == lock["generator"]
    assert sha(HERE/"prepare.py") == lock["preflight"]
    for name, digest in post_trial(lock["code"]).items():
        assert sha(HERE.parents[1]/name) == digest
    cases = make_cases()
    assert cases.keys() == keys.keys() == lock["boards"].keys()
    for name,(board,labels) in cases.items():
        f = HERE/"boards"/(name+".json")
        assert f.read_bytes() == encode(board)
        assert sha(f) == keys[name]["sha256"] == lock["boards"][name]["sha256"]
        assert labels == keys[name]["labels"]
        assert set(board) == {"schemaVersion","components","nets"}


def test_new_wiring():
    agent = HERE.parent
    old = list((agent/"integrated09/bench").glob("*.json")) + [agent/"filter09/two_returns.json"]
    old += [f for group in ("frozen","derived09") for f in (agent/group).glob("*/input.json")]
    seen = {topology(read(f)) for f in old}
    for b,_ in make_cases().values():
        fingerprint = topology(b)
        assert fingerprint not in seen
        seen.add(fingerprint)


def test_citation_count_and_location_required():
    target = dict(task="input", at="U9.2", count="0", verdict="missing_input_capacitor")
    a = dict(at1="U9.2", verdict1="missing_input_capacitor", count1="0")
    assert classify(target,a,{}) == "correct"
    assert classify(target,dict(a, count1="1+"),{}) == "wrong_count"
    assert classify(target,dict(a, at1="C1.2"),{}) == "missing_or_wrong_pin"
    assert classify(target,dict(a, at2="U9.2", verdict2=a["verdict1"], count2="0"),{}) == "missing_or_wrong_pin"
    rating = dict(task="rating", at="C2.1", verdict="LOW_RATING")
    assert classify(rating,dict(item1="C2.1@E1@LOW_RATING"),{"C2.1":"E2"}) == "bad_citation"


def test_gains_and_regressions_share_denominator():
    rows = [dict(first=a, final=b, rechecked=True, supported=b)
            for a,b in ((False,True),(False,True),(True,False),(True,True))]
    assert stats(rows) == dict(n=4,first=2,final=3,deltaPP=25.0,gained=2,lost=1,rechecked=4,supported=3)
    assert board_interval([dict(items=rows)],100) == [25.0,25.0]


def test_release_indicators():
    result = read(HERE/"paired.json")
    s = summarize(result)
    assert s["groups"]["all"]["n"] == 80
    assert s["groups"]["unknown"]["n"] == 9
    assert s["injected"] == 34
    assert s["executed"] == 0
    for field, value in [("first",1), ("index",5), ("task","unregistered")]:
        broken = copy.deepcopy(result)
        broken["boards"]["b01"]["items"][0][field] = value
        with pytest.raises(ValueError):
            validate_public(broken)
    broken = copy.deepcopy(result)
    broken["boards"].pop("b02")
    with pytest.raises(ValueError):
        validate_public(broken)
