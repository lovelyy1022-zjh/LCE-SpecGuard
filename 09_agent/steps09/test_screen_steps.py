"""Offline regression checks. Rule alerts never participate in paired model scoring."""
import pytest
from screen_steps import screen, report
from fixtures_steps import cases, encode
from staged import HERE

BENCH = HERE.parent/"integrated09/bench"


def test_offline_alerts_all_regression_boards():
    for board, labels in cases().values():
        data = screen(encode(board))
        assert data["mode"] == "rule-only" and not data["executed"] and not data["ready"]
        assert len(data["rows"]) == 3
        for x in labels:
            r, = [r for r in data["rows"] if r["net"] == x["net"]]
            assert r["pins"] == x["allowed"] and r["net"] in report(data)
            if x["verdict"] in ("BYPASS_PRESENT","compliant:pullup_present"):
                assert r["state"] == "pass" and not r["alert"]
            else:
                assert r["state"] == "review" and r["alert"] == x["verdict"]


@pytest.mark.parametrize("before,after,net", [(b"100nF",b"unknown","3V3"),(b"4.7k",b"unknown","SCL"),
                                               (b"VSS",b"EN","3V3")])
def test_missing_facts_stay_pending(before,after,net):
    data = screen((BENCH/"h09.json").read_bytes().replace(before,after))
    x, = [r for r in data["rows"] if r["net"] == net]
    assert x["state"] == "pending" and not x["alert"] and x["reason"] in report(data)


def test_input_filter_is_not_decoupling():
    data = screen((HERE.parent/"filter09/two_returns.json").read_bytes())
    assert not any(r["net"]=="FEED" for r in data["rows"])


@pytest.mark.parametrize("name,missing", [("h09",set()),("h10",{"missing_pullup","missing_decoupling"}),
                                         ("h11",{"missing_pullup"}),("h12",{"missing_decoupling"})])
def test_older_boards(name,missing):
    data = screen((BENCH/(name+".json")).read_bytes())
    assert {x["alert"] for x in data["rows"] if x["alert"]} == missing
