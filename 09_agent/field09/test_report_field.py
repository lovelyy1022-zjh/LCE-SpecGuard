from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))

from report_field import counts, recount


def test_unrelated_alarm_and_invalid_raw():
    rows = [dict(group="main",valid=False,raw=[],sites=[],truth=[]),
            dict(group="main",valid=True,raw=["open:R2.1"],sites=["open:R1.1"],truth=["open:R2.1"])]
    for r in rows:
        r.update(written=False,restored=False,review=True)
    raw = counts(rows,"raw")
    final = recount(rows)["main"]["final"]
    assert raw["invalid"]==1 and raw["correct"]==1 and raw["siteHits"]==1
    assert final["correct"]==2 and final["siteHits"]==0 and final["hits"]==1
    assert not final["written"] and final["review"]==2


def test_report_replay_if_bundled():
    from report_field import load,verify
    p = Path(__file__).with_name("report.json")
    if p.exists():
        doc = load(p)
        verify(doc)
        assert doc["plan"]=="83dcd34ea777b61279b037ee3727a0c1ebd29fbab25efca84a208a02c649cd95"
        assert len(doc["rows"])==160
