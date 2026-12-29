from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import review_guard as guard


def test_copied_options(monkeypatch):
    ids=[dict(ref=f"R{i}",pad="",kind=kind) for i in range(1,5) for kind in ("value","common")]
    monkeypatch.setattr(guard,"project",lambda raw:(b"",dict(enumerate(ids))))
    answer=dict(uncertain=False,alerts=ids)
    assert set(guard.quality(None,answer))=={"same component reported equal and unequal",
        "review saturated","copied option prefix"}
    assert guard.quality(None,dict(uncertain=False,alerts=ids[1:2]))==[]
    assert guard.quality(None,None)==["no valid model result"]


def test_review_untouched_branches(monkeypatch):
    monkeypatch.setattr(guard,"analyze",lambda pair:({},dict(C2={},R1={},R2={}),{}))
    monkeypatch.setattr(guard.evidence,"inspect",lambda pair:dict(R2=dict(q=1,observed=1,selected=True)))
    branch=dict(plan=dict(edits=["open:C2.1"]),proofs={})
    result=guard.checklist({},branch)
    assert result["checkUntouched"]==["R1"] and not result["wholeBoardRelease"]
    branch["proofs"]["R2"]=dict(conflict=True)
    assert guard.unverified({},branch)==["R1","R2"]


def test_published_totals():
    import json
    from recount_bench import summary
    root=Path(__file__).resolve().parent
    data=json.loads((root/"report.json").read_bytes())
    assert summary(data["rows"])==data["summary"]
    quality=json.loads((root/"quality.json").read_bytes())
    assert quality["seal"]==data["seal"]
    assert set(quality["quality"])==set(data["votes"])
    assert set(quality["manual"])=={r["id"] for r in data["rows"] if r["C"]["offered"] and r["group"]=="main"}
