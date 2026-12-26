"""Pure branch tests. Run from the checkout, with no installed package required."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from lce_specguard.branch_checks import check_branch, verify, recommend


def branch(kind, r, limits, unit, **params):
    second = {"divider":"lower", "pullup":"load", "rc":"capacitor"}.get(kind)
    nodes = ["P", "X", "0"] if second else ["P", "0"]
    edges = {"R":list(reversed(nodes[:2]))}
    if second:
        edges[second] = nodes[1:]
    return (dict(kind=kind, nodes=nodes, range=limits, unit=unit, **params),
            dict(id="main", resistance=r, connections=edges))


@pytest.mark.parametrize("spec, obs, value", [
    (*branch("divider", "2 kΩ", ["0.333", "0.334"], "V", supply="1 V", lower="1 kΩ"), "1/3"),
    (*branch("pullup", "1.25 kΩ", [2800, 2810], "mV", supply="3.3 V", load="400 μA"), "2800"),
    (*branch("rc", "0.01 MΩ", [1, 22], "µs", capacitor={"value":"2.2","unit":"nF"}), "22"),
    (*branch("series", "220 Ω", [15, 15], "mA", supply="3300 mV"), "15")
])
def test_exact_fractions_and_closed_bounds(spec, obs, value):
    before = deepcopy((spec, obs))
    row = check_branch(spec, obs)
    assert row["pass"] and row["value"] == value and row["unit"] == spec["unit"]
    assert before == (spec, obs)
    json.dumps(row, allow_nan=False)


def test_no_rounding_before_comparison():
    spec, obs = branch("divider", "2 kΩ", [0, "0.333333333333333333"], "V",
                       supply="1 V", lower="1 kΩ")
    result = verify({"main":spec}, [obs])
    assert result["status"] == "resolved" and result["pass"] is False
    assert result["checks"][0]["value"] == "1/3"


@pytest.mark.parametrize("change", [
    dict(unit="uA"), dict(supply="0 V"), dict(load="1 mA"), dict(load="4 F"),
    dict(range=[25, 10]), dict(range=[1.1, 5]), dict(nodes=["P","P","0"]),
    dict(diode="unmodeled"), dict(kind="unknown")
])
def test_physics_and_missing_evidence_remain_unknown(change):
    spec, obs = branch("pullup", "10 kΩ", [0, 5], "V", supply="5 V", load="1 µA")
    result = verify({"main":dict(spec, **change)}, [obs])
    assert result["status"] == "unknown" and not result["pass"]


def test_electrical_endpoints_and_reversed_sink():
    spec, obs = branch("pullup", "10 kΩ", [0, 5], "V", supply="5 V", load="1 µA")
    for edges in ({"R":["P","X"]}, {"R":["P","0"],"load":["X","0"]},
                  {"R":["X","X"],"load":["X","0"]}, {"R":["P","X"],"load":["0","X"]}):
        assert check_branch(spec, dict(obs, connections=edges))["status"] == "unknown"


def test_independent_inventory_and_mixed_faults():
    s, a = branch("rc", "4 kΩ", [3, 5], "µs", capacitor="1 nF")
    t, b = branch("series", "1 kΩ", [2, 4], "mA", supply="3 V")
    b["id"] = "aux"
    specs = {"main":s, "aux":t}
    assert verify(specs, [b, a])["pass"]
    for batch in ([], [a], [a, a], [a, b, b], [a, b, dict(a, id="foreign")], [a, None]):
        result = verify(specs, batch)
        assert not result["pass"] and result["checks"] and result["status"] == "unknown"
    assert not verify({}, [])["pass"]
    result = verify(specs, [a, dict(b, resistance="200 Ω")])
    assert result["status"] == "resolved" and [r["pass"] for r in result["checks"]] == [True, False]


def test_unique_requires_complete_candidates_and_distinct_ids():
    spec, obs = branch("series", "1 kΩ", [2, 4], "mA", supply="3 V")
    a = dict(id="one", resistance="1000 Ω")
    b = dict(id="two", resistance="200 Ω")
    edges = obs["connections"]
    assert recommend(spec, edges, [a, b])["recommendation"] == "one"
    for choices in ([b], [a, dict(b, resistance="1 kΩ")]):
        result = recommend(spec, edges, choices)
        assert result["status"] == "resolved" and result["recommendation"] is None
    for choices in ([], [a, dict(b, resistance="0 Ω")], [a, dict(b, id="one")], [a, {}]):
        result = recommend(spec, edges, choices)
        assert result["status"] == "unknown" and result["recommendation"] is None
