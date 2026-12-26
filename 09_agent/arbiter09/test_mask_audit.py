"""No holdout data required."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from mask_audit import count


def test_separate_interval_and_exact():
    test=dict(valid=True,estimate=5000,interval=[500,10000])
    assert count(test,1000)["inInterval"]==1
    assert count(test,1000)["within2"]==0
    assert count(test,10000)["within2"]==1
    assert count(test,10000)["exact"]==0
    assert count(test,5000)["exact"]==1
    assert count(test,0)["within2"]==0
    assert count(test,None)["unparsed"]==1
    assert count(dict(valid=False),5000)["abstain"]==1
