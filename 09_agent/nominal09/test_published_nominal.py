"""Check the published primary, historical, and exploratory cohorts separately."""
import json
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from recount_nominal import recount,agreement


def load(name):
    return json.loads((HERE/name).read_bytes())


def test_complete_grading():
    data=load("report.json")
    stats=recount(data)
    assert data["apiCalls"]==0
    assert stats["main"]["C"]["locations"]==360
    assert stats["residual"]["C"]["locations"]==36
    assert all(r["C"]["commonWritten"]<=r["C"]["commonPreview"] for r in data["rows"])


def test_frozen_replay():
    data=load("history.json")
    assert agreement(data["votes"])==data["order"]
    assert len(data["decisions"])==66 and len(data["votes"])==36
    assert set(data["votes"])=={r["token"] for r in data["decisions"].values()}
    assert all(r["A"]>=r["B"]>=r["C"] for r in data["decisions"].values())


def test_exploratory_ledger_separate():
    main={r["id"]:r for r in load("report.json")["rows"]}
    side=load("assembly_results.json")
    follow=load("recheck.json")
    assert follow["phase"]=="post-unseal diagnostic copies only"
    assert set(follow["rows"])=={k for k,r in main.items() if r["board"] in side["boards"]}
    for g,group in follow["groups"].items():
        rows={k:x for k,x in follow["rows"].items() if x["group"]==g}
        assert {field:sum(r[field] for r in rows.values()) for field in group}==group
        assert group["common"]==side["groups"][g]["common"]
        for k,r in rows.items():
            assert r["promotedInMain"]==main[k]["C"]["written"]
            assert r["local"]==main[k]["local"]
            assert len(r["bom"])==r["wrong"]+r["hits"]
            assert not set(r["bom"])&{s.partition(":")[2].split(".")[0] for s in r["local"]}
