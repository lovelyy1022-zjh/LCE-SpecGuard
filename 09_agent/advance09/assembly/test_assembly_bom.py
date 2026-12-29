"""Independent metadata checks on synthetic tables."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from advance09.assembly import bom


def test_explicit_ohm_and_rated():
    assert bom.rated("R", "200E") == (200, None, None)
    assert bom.rated("R", "100e") == (100, None, None)
    assert bom.rated("R", "4k7 ±1%") == (4700, None, 1)
    assert bom.rated("C", "10uF, 16V") == (10_000_000, 16, None)
    assert bom.rated("C", "22uF 10% /6.3V") == (22_000_000, 6.3, 10)
    for k, v in [("R", "1e3"), ("C", "220E"), ("R", "1E-1"), ("C", "1n/50V/25V"),
                 ("C", "100n 0V"), ("R", "1E / 2E"), ("R", "1M -1%")]:
        assert bom.rated(k, v) == (None, None, None)


def test_roles_and_auxiliary_fields():
    fields = ["Qty", "Value", "Device", "Package", "Parts", "Description",
              "SPICEPREFIX", "SPICEMODEL", "POPULARITY", "VOLTAGE_RATING"]
    rows = [
        ["1", "220E", "R-US_R0402", "R0402", "R1", "resistor", "R", "A1", "4", ""],
        ["1", "10uF, 16V", "C-EUC0805", "C0805", "C1", "cap", "C", "", "", "16V"],
        ["1", "10uF, 16V", "C-EUC0805", "C0805", "C2", "cap", "C", "", "", "10V"],
        ["1", "TT-10GL", "TT-10GLSMD", "TT-10GL", "R7", "trimmer potentiometer", "", "", "", ""],
        ["1", "", "R-TRIMM64W", "RTRIM64W", "R8", "trimmer", "", "", "", ""],
    ]
    widths = [max(map(len, column)) + 1 for column in zip(fields, *rows)]
    raw = "\n".join("".join(s.ljust(n) for s, n in zip(row, widths)).rstrip()
                    for row in [fields, *rows]).encode()
    result = bom.load(raw)
    r = result["R1"]
    assert (r["q"], r["device"]) == (220, "R-US_R0402")
    assert r["attrs"] == dict(SPICEPREFIX="R", SPICEMODEL="A1", POPULARITY="4")
    assert result["C1"]["voltage"] == 16
    assert result["C2"]["q"] is None and "rating_disagreement" in result["C2"]["conflicts"]
    assert result["R7"]["role"] == "trimmer" and result["R7"]["trimmer"] == "TT-10GL"
    assert result["R7"]["q"] is result["R8"]["q"] is result["R8"]["trimmer"] is None


def test_irreconcilable_metadata():
    raw = b"Designator,Value,SPICEPREFIX,SPICEPREFIX,Device\nR1,100e,R,Q,RR\nR2,100e,R,R,XX\n"
    rows = bom.load(raw)
    assert not rows["R1"]["attrs"] and rows["R1"]["q"] is None
    assert rows["R2"]["attrs"]["SPICEPREFIX"] == "R"


def test_dnp_blocked_before_new_decoder():
    raw = b"Designator,Value,DNP\nR1,200E,YES\nR2,10E,NO\nR2,10E,NO\n"
    rows = bom.load(raw)
    assert all(not r["attrs"] and not r["q"] and r["conflicts"] for r in rows.values())
