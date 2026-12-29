"""Cross-check summary counters, frozen paths and board-level success without test fixtures."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import stage_recount


def test_public_protocol():
    data = json.loads((HERE/"report.json").read_bytes())
    assert data["summary"] == stage_recount.summary(data["rows"])
    assert data["seed"] == 28091247 and data["modelCalls"] == 0
    for item in ("position_scan.py", "staged_batch.py", "staged_repair.py", "stage_grade.py",
                 "stage_recount.py", "sources/sources.json", "production/bom.py", "production/placement.py",
                 "rebuild/bom_geometry.py", "protocol.md"):
        value = (HERE/item).read_bytes().replace(b"\r\n", b"\n")
        assert sha256(value).hexdigest() == data["revision"]["staged09/"+item]
    sources = json.loads((HERE/"sources"/"sources.json").read_bytes())
    for source in sources["projects"]:
        contract = data["contracts"][source["id"]]
        assert contract == dict(assembly=source["assembly"]["sha256"], revision=source["commit"],
                                placements={s: v["sha256"] for s, v in source["placement"].items()})


def test_repair_endpoints():
    data = json.loads((HERE/"report.json").read_bytes())
    main = [r for r in data["rows"] if r["group"] == "main"]
    for k in "ABC":
        metrics = data["summary"]["main"][k]
        assert len(main) == 240 and sum(bool(r["truth"]) for r in main) == 204
        assert sum(len(r["truth"]) for r in main) == 360
        assert sum(r["commonFault"] for r in main) == 72
        assert len([r for r in main if len(r["truth"]) == 3]) == 48
        checks = Counter()
        for r in main:
            a = r[k]
            assert not a["ok"] or (a["written"] and a["previewOK"] and r["truth"])
            checks["withCorrectRelease"] += a["commonPreview"] if a["ok"] else 0
            checks["restored"] += a["commonPreview"]
            checks["bad"] += a["written"] and not a["ok"]
            checks["accepted"] += a["ok"]
            checks["triple"] += a["ok"] and len(r["truth"]) == 3
            checks["rejected"] += a["previewOK"] and bool(r["truth"]) and not a["written"]
        assert (checks["bad"], checks["accepted"], checks["rejected"]) == (
            metrics["misrepair"], metrics["repaired"], metrics["falseReject"])
        assert checks["restored"] == metrics["restored"]
        assert checks["withCorrectRelease"] <= metrics["restoredInRelease"]
        assert checks["triple"] == data["summary"]["triple"][k]["repaired"]
        print(k, dict(checks))


def test_rejects_forged_acceptance():
    import pytest
    rows = json.loads((HERE/"report.json").read_bytes())["rows"]
    rows[0]["C"]["written"] = not rows[0]["C"]["written"]
    with pytest.raises(ValueError):
        stage_recount.summary(rows)
