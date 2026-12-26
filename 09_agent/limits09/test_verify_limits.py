from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import verify_limits as v
import pytest


def sample(a,b,c,good=True):
    verdict=dict(ok=good,strict=good,written=True)
    return dict(truth=["open:R1.2"],patched=b,control=dict(written=a),final=dict(written=c),
                previousCandidate=verdict,candidate=verdict)


def test_abc_pair():
    rows=[sample(False,True,True),sample(True,False,False,False),sample(True,True,False)]
    scores=v.summarize(rows)
    assert scores["control"]["falseReject"]==1
    assert scores["control"]["bad"]==1
    assert scores["corrected"]["ok"]==2
    assert scores["final"]["ok"]==1
    assert scores["adjustedGate"]==dict(addedCorrect=1,withdrawnWrong=1)
    assert scores["solverAndReview"]==dict(withdrawnCorrect=1)


def test_no_empty_rate():
    assert v.score([],"final")["recoveredPct"] is None
    row=sample(False,True,False,False)
    row["previousCandidate"]["written"]=False
    with pytest.raises(ValueError):
        v.score([row],"corrected")
