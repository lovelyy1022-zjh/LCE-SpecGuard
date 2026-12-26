"""Exercise the optional screen against physically plausible counterexamples."""
from copy import deepcopy
import json

from residual_review import evidence, review
from smoke import fixture
from bench import parse_pair, serial


def component(device, pins, pkg="QFN", value=""):
    return dict(kind="", device=device, pkg=pkg, value=value, groups=[pins], nodes=list(pins.values()))


def part(kind, value, a, b, pkg="0603"):
    return dict(kind=kind, value=value, device="GEN", pkg=pkg, nodes=[a, b], groups=[])


def test_pullups_need_real_pins_and_the_same_rail():
    board = {
        "U1": component("sensor", {"VDD":"3.3V", "GND":"GND", "SDA":"N$1", "SCL":"N$2"}),
        "R1": part("R", "10k", "N$1", "3.3V"),
        "R2": part("R", "330k", "N$2", "3.3V"),
    }
    result, = evidence(board)
    assert result["support"] == ["U1"] and result["slowRiseUsAt50pF"] > 10
    assert result["refs"] == ["R1", "R2"]
    assert not evidence(dict(board, R2=part("R", "330k", "N$2", "VCC")))
    assert not evidence(dict(board, R2=part("R", "47k", "N$2", "3.3V")))
    assert not evidence(dict(board, R4=part("R", "10k", "N$2", "3.3V")))
    assert not evidence(dict(board, U1=component("HEADER", board["U1"]["groups"][0])))


def test_verified_dual_mos_paths_and_ambiguous_bridge():
    board = {
        "IC1": component("sensor", {"VDD":"1.8V", "GND":"GND", "SDA/SDI":"A", "SCL/SCK":"B"}),
        "Q1": component("MOS", {"S":"A", "D":"K", "G":"1.8V"}),
        "Q2": component("MOS", {"S":"B", "D":"L", "G":"1.8V"}),
        "R1": part("R", "8.2k", "K", "5V"),
        "R2": part("R", "1M", "L", "5V"),
    }
    result, = evidence(board)
    assert result["support"] == ["IC1", "Q1", "Q2"]
    assert not evidence(dict(board, Q3=deepcopy(board["Q2"])))
    board["Q1"]["groups"][0]["G"] = "3.3V"
    assert not evidence(board)


def test_cross_cap_and_complementary_pins_are_both_required():
    board = {
        "U1": component("amp", {"IN+":"A", "IN-":"B", "GND":"GND", "VDD":"VDD"}),
        "R1": part("R", "1k", "A", "T1"),
        "R2": part("R", "1k", "T2", "B"),
        "C1": part("C", "100nF", "A", "GND"),
        "C2": part("C", "1nF", "GND", "B"),
        "C3": part("C", "220nF", "A", "B"),
    }
    result, = evidence(board)
    assert result["legs"] == [["R1", "C1"], ["R2", "C2"]]
    assert not evidence(dict(board, R2=part("R", "100k", "B", "T2")))
    del board["C3"]
    assert not evidence(board)


def test_oscillator_needs_both_pins_and_a_resonator():
    board = {
        "U1": component("clock", {"XIN32":"A", "XOUT32":"B", "GND":"GND", "VDD":"VDD"}),
        "Y1": component("CRYSTAL", {"1":"A", "2":"B"}),
        "C1": part("C", "18pF", "A", "GND"),
        "C2": part("C", "1pF", "B", "GND"),
    }
    result, = evidence(board)
    assert result["support"] == ["U1", "Y1"]
    assert not evidence(dict(board, C2=part("C", "15pF", "B", "GND")))
    del board["Y1"]
    assert not evidence(board)


def test_repeated_ic_pin_needs_independent_matching_circuit():
    board = {
        "U1": component("SENSOR", {"VDD":"VIN", "VREG":"LEFT", "EN":"VIN", "GND":"GND", "D":"X"},
                        value="CHIP-1"),
        "U2": component("SENSOR", {"VDD":"VIN", "VREG":"RIGHT", "EN":"VIN", "GND":"GND", "D":"Y"},
                        value="CHIP-1"),
        "C1": part("C", "22uF", "LEFT", "GND", "0805"),
        "C2": part("C", "22nF", "RIGHT", "GND", "0805"),
    }
    before = deepcopy(board)
    row, = evidence(board)
    assert row["ratio"] > 999 and row["pin"] == "VREG"
    assert board == before
    assert not evidence(dict(board, C3=part("C", "10uF", "GND", "RIGHT")))
    assert not evidence(dict(board, C2=part("C", "22nF", "RIGHT", "GND", "0402")))
    board["U1"]["value"] = "CHIP-2"
    assert not evidence(board)


def test_regulator_input_and_output_are_not_equivalent():
    board = {
        "U1": component("VREG", {"VIN":"VIN", "OUT1":"3.3V", "OUT2":"1.8V", "GND":"GND"}),
        "C1": part("C", "22uF", "VIN", "GND", "0805"),
        "C2": part("C", "22nF", "3.3V", "GND", "0805"),
        "C3": part("C", "22uF", "1.8V", "GND", "0805"),
    }
    assert not evidence(board)


def test_gate_keeps_independent_veto_and_does_not_edit_inputs():
    original = fixture()
    prior = deepcopy(original)
    base = {"blocks":[], "concerns":["external"]}
    result = review(original, original, baseline=base)
    assert "external" in result["concerns"]
    assert base == {"blocks":[], "concerns":["external"]}
    json.dumps(result, allow_nan=False)
    doc = parse_pair(original)
    doc["brd"].find(".//element[@name='R1']").set("x", "55")
    bad = review(original, serial(doc))
    assert bad["blocks"] and bad["evidence"] == []
    assert original == prior

def test_indicator_upper_bound_requires_isolated_series_connection():
    board = {"D1": component("LED", {"A":"UNNAMED", "C":"GND"}),
             "R5": part("R", "1M", "UNNAMED", "3.3V")}
    row, = evidence(board)
    assert abs(row["upperMicroamps"] - 3.3) < .001
    assert not evidence(dict(board, R5=part("R", "1M", "UNNAMED", "VCC")))
    assert not evidence(dict(board, R5=part("R", "47k", "UNNAMED", "3.3V")))
    assert not evidence(dict(board, R2=part("R", "100", "UNNAMED", "3.3V")))
    assert not evidence(dict(board, D1=component("LED", {"A":"GND", "C":"UNNAMED"})))


def test_readback_only(tmp_path):
    import pytest
    from residual_review import review_folders

    a, b = tmp_path / "input", tmp_path / "output"
    pair = fixture()
    for folder in (a, b):
        folder.mkdir()
        for ext, content in pair.items():
            (folder / ("project." + ext)).write_bytes(content)
    def snapshot():
        return {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    original = snapshot()
    assert review_folders(a, b) == review(pair, pair)
    with pytest.raises(ValueError):
        review_folders(a, a)
    assert snapshot() == original
