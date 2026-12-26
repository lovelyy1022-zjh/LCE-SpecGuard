"""Unit tests use fabricated net names and ideal operating points only."""
import json

import pytest

from lce_specguard.steady_logic import Inverter, LogicGraph


def charge(gates, net="sense"):
    return LogicGraph({"supply": 1, "ref": 0, "uncertain": None}, gates).evaluate(
        "TP4056", net, ref="CHG")


def test_reverse_unordered_path_evidence_and_independent_bad_branch():
    chain = [Inverter("IC", 4, "mid", "sense"), Inverter("IC", 5, "spare", "spare"),
             Inverter("IC", 2, "supply", "mid"), Inverter("IC", 6, "mid", "unused")]
    result = charge(chain)
    assert result["answer"] == "允许"
    assert charge(reversed(chain)) == result
    assert [c["net"] for c in result["checks"]] == ["supply", "mid", "sense", "sense"]
    assert [c["level"] for c in result["checks"]] == [1, 0, 1, 1]
    assert result["checks"][-1]["pin"] == "CE"
    assert json.loads(json.dumps(result)) == result


@pytest.mark.parametrize("gates,net,reason", [
    ([], "sense", "floating"),
    ([], "uncertain", "unknown_source"),
    ([Inverter("Q", 1, "", "sense")], "sense", "unconnected"),
    ([Inverter("Q", 1, "next", "sense"), Inverter("Q", 3, "sense", "next")],
     "sense", "feedback"),
    ([Inverter("Q", 1, "supply", "sense"), Inverter("Q", 2, "supply", "sense")],
     "sense", "multiple_drivers"),
    ([Inverter("Q", 1, "ref", "supply")], "supply", "multiple_drivers"),
    ([Inverter("Q", 1, "ref", "one"), Inverter("Q", 1, "ref", "sense")],
     "sense", "duplicate_channel"),
])
def test_ambiguous_drives_do_not_get_default_levels(gates, net, reason):
    result = charge(gates, net)
    assert result["status"] == "unknown" and result["answer"] is None
    assert result["checks"][0]["reason"] == result["reason"] == reason
    assert all(row["level"] is None for row in result["checks"])


def test_deep_chain_uses_exact_polarity_without_recursion():
    gates = [Inverter(f"G{i}", 1, f"x{i}", f"x{i+1}") for i in range(1101)]
    graph = LogicGraph({"x0": 1}, gates)
    assert graph.evaluate("BME280", "x1101", ref="T", i2c=True)["answer"] == "0x76"
    assert graph.evaluate("BME280", "x1100", ref="T", i2c=True)["answer"] == "0x77"
    assert graph.evaluate("BME280", "x1100", ref="T")["answer"] is None


@pytest.mark.parametrize("reset,node,ctrl,answer", [
    ("L", None, None, "低"), ("L", 10, 1900, "低"),
    ("H", 1000, 2001, "高"), ("H", 1001, 2001, None),
    ("H", 800, 1600, None), ("H", 1350, 1350, None), ("H", 1401, 1400, "低"),
    ("H", True, 2000, None), ("H", 400, 0, None), ("H", -1, 2000, None),
    ("missing", 1800, 1600, None),
])
def test_timer_reset_and_exact_thresholds(reset, node, ctrl, answer):
    result = LogicGraph({"H": 1, "L": 0}, []).evaluate(
        "TLC555", reset, ref="timer", node_mv=node, control_mv=ctrl)
    assert result["answer"] == answer
    assert result["status"] == ("unknown" if answer is None else "resolved")


@pytest.mark.parametrize("bad", [True, 1.0, 2, "high"])
def test_rails_require_explicit_logic_levels(bad):
    with pytest.raises(ValueError):
        LogicGraph({"H": bad}, [])
