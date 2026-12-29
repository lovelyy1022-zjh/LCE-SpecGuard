"""Re-evaluate the post-study table against the locked primary decisions."""
from pathlib import Path
from hashlib import sha256
import json
import sys
import pytest

HERE=Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from evidence_replay import original_number


@pytest.mark.parametrize("mpn", ["8,85012E+11", "8.85012E11"])
def test_cross_reference(mpn):
    assert original_number(mpn,"710-885012105010","885012105010")
    assert not original_number(mpn,"710-885012105010","885012105011")
    assert not original_number(mpn,"710-885112105010","885112105010")
    assert not original_number(mpn,"","885012105010")
    assert not original_number(mpn,"710-885012105010","")


def test_rounded_number_alone_not_enough():
    for text in ("8E11", "8.85012E+13", "8,85012", "8.85012E-11", "8.85E11"):
        assert not original_number(text, "710-885012105010", "885012105010")


def test_post_replay():
    report=json.loads((HERE/"replay.json").read_bytes())
    initial=json.loads((HERE.parent/"iterate09"/"report.json").read_bytes())
    assert report["postStudy"] and not report["production"]
    assert report["lock"] == initial["lock"]
    for path, expected in report["revision"].items():
        assert sha256((HERE/path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()==expected
    old={r["id"]:r for r in initial["rows"]}
    assert len({v["id"] for v in report["changes"]})==len(report["changes"])
    for decision in report["changes"]:
        original=old[decision["id"]]
        assert decision["board"]==original["board"] and decision["group"]==original["group"]
        if decision["additional"]:
            assert original["C"]["offered"] and not original["C"]["written"] and not decision["proposed"]
            assert original["C"]["correct"]==decision["correct"]
        else:
            assert decision["proposed"] and not decision["correct"]
        assert set(decision["hits"]) <= set(decision["proposed"]) & set(original["truth"])
        assert not set(decision["hits"]) & set(original["C"]["hits"])
