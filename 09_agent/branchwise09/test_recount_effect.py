import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from recount_effect import wins


def case(board, a, c):
    def result(mode):
        return dict(sites=["value:C1"], offered=True, correct=mode != "bad",
                    written=mode != "refuse", ok=mode == "ok")
    return dict(board=board, truth=["value:C1"], A=result(a), C=result(c))


def test_omit_entire_project_with_unequal_sizes():
    rows = [case("x","refuse","ok")]*2 + [case("y","ok","ok")]
    result = wins(rows, "A", "C")
    assert result["endToEnd"] == dict(deltaPP=66.6667, n=2, low=0, high=100)
    assert result["falseReject"] == dict(deltaPP=-66.6667, n=2, low=-100, high=0)
    assert result["misrepair"] == dict(deltaPP=0, n=1, low=0, high=0)


def test_zero_denominators_remain_undefined():
    result = wins([case("solo","bad","refuse")], "A", "C")
    for name in ("misrepair","falseReject"):
        assert result[name] == dict(deltaPP=None, n=0, low=None, high=None)
