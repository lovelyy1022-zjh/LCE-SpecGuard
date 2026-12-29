"""Synthetic tests, no reference design or blind-test output required."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import recover_slot as trial


def test_rail():
    assert trial.power("+5V") == 5.0
    assert trial.power("3V3") == pytest.approx(3.3)
    for n in ("BAT+", "VCC", "100V", "5V1_2", "RESET"):
        assert trial.power(n) is None


def test_budget():
    plan = trial.estimate(5)
    assert plan["chosen"] == 10000
    assert plan["lowOhms"] == 5000
    assert plan["highOhms"] == 20000
    assert len(plan["alternatives"]) > 1
    assert all(row["releasedV"] >= 4.5 and row["sinkMA"] <= 1 for row in plan["alternatives"])
    assert [trial.estimate(5, sink_ma=s)["chosen"] for s in (.5, 1., 2.)] == [15000, 10000, 6800]
    assert trial.estimate(5, sink_ma=.01)["chosen"] is None
    assert trial.estimate(3.3)["chosen"] == 6800
    with pytest.raises(ValueError):
        trial.estimate(5, leakage_ua=0)
    with pytest.raises(ValueError):
        trial.estimate(float("nan"))


def test_require_strong_topology():
    nets = ["+3V3", "N$1", "GND", "AA", "BB", "CC"]
    chip = ("controller", "plain", list(zip(("VDD", "NRST", "GND", "PC4/MOSI", "MISO", "SCK"), nets)))
    header = ("CONN6", "plain", [(str(index), name) for index, name in enumerate(nets)])
    assert trial.reset_bus([chip, header], "+3V3", "N$1")
    assert not trial.reset_bus([chip, header], "+3V3", "RESET")
    assert not trial.reset_bus([chip, header], "+3V3", "AA")
    assert not trial.reset_bus([chip], "+3V3", "N$1")
    assert not trial.reset_bus([chip, ("CONN6", "", header[2][:-1])], "+3V3", "N$1")
    assert not trial.reset_bus([chip, ("DIP6", "", header[2])], "+3V3", "N$1")
    chip[2][-1] = ("SCK", "BB")
    assert not trial.reset_bus([chip, header], "+3V3", "N$1")


@pytest.fixture
def grader_import(monkeypatch):
    """Mirror the CLI's reblind09 import when equiv09 ran first in the same process."""
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from reblind09 import equivalence
    monkeypatch.setitem(sys.modules, "equivalence", equivalence)


def test_sealed(tmp_path, grader_import):
    output = tmp_path / "preview"
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    trial.propose(inbox, output)
    with pytest.raises(FileExistsError):
        trial.propose(inbox, output)
    (output / "proposals.json").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="proposal seal"):
        trial.grade(tmp_path / "unused", output)


def test_reject_installed(monkeypatch):
    monkeypatch.setattr(trial, "analyze", lambda _: ({}, {"R17": {}}, None))
    assert trial.infer({"sch": b"MOSI MISO SCK"}) == (None, "installed resistor")
    assert trial.infer({"sch": b"MOSI MISO"}) == (None, "no SPI pin names")


def test_anonymous_ref():
    from xml.etree.ElementTree import fromstring
    doc = {"sch": fromstring('<parts><part name="R90001"/></parts>'),
           "brd": fromstring('<elements><element name="R90002"/></elements>')}
    assert trial.anonymous(doc) == "R90003"
    assert list(doc["sch"])[0].get("name") == "R90001"


def test_refuse_invalid_scope(tmp_path, grader_import):
    seal = trial.emit(tmp_path / "proposals.json", {"../bad": {}})
    (tmp_path / "seal.txt").write_text(seal)
    with pytest.raises(ValueError, match="invalid case key"):
        trial.grade(tmp_path / "unused", tmp_path)


def test_low_margin_tie():
    # Geometric optimum exactly between adjacent E12 values with equal normalized margins.
    assert trial.estimate(5, leakage_ua=5 * .1 * 1e6 / 24000)["chosen"] is None
