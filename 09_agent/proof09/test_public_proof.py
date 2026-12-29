"""Cross-check summary counters, frozen paths and board-level success without test fixtures."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import proof_recount


def test_public_protocol():
    data = json.loads((HERE/"report.json").read_bytes())
    assert data["summary"] == proof_recount.summary(data["rows"])
    assert data["seed"] == 28091247 and data["modelCalls"] == 0
    for item in ("proof_annotations.py", "proof_batch.py", "proof_repair.py", "proof_grade.py", "proof_recount.py", "proof_delta.py",
                 "sources/sources.json", "sources/fresh_proof.py", "shape/shape_proof.py",
                 "sources/partlist.py", "evidence/evidence_proof.py", "protocol.md"):
        value = (HERE/item).read_bytes().replace(b"\r\n", b"\n")
        assert sha256(value).hexdigest() == data["revision"]["proof09/"+item]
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
        assert sum(map(lambda r: r["commonFault"], main)) == 72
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
        assert checks["withCorrectRelease"] == metrics["correctReleaseCommon"] <= metrics["restoredInRelease"]
        assert checks["triple"] == data["summary"]["triple"][k]["repaired"]
        print(k, dict(checks))


def test_rejects_forged_acceptance():
    import pytest
    rows = json.loads((HERE/"report.json").read_bytes())["rows"]
    rows[0]["C"]["written"] = not rows[0]["C"]["written"]
    with pytest.raises(ValueError):
        proof_recount.summary(rows)

def test_control_and_cross_checks():
    data = json.loads((HERE/"report.json").read_bytes())
    for file in ("footprint.py", "markings.py"):
        path = "iterate_extra09/"+file
        assert data["revision"][path] == sha256((HERE.parent/path).read_bytes().replace(b"\r\n",b"\n")).hexdigest()
    for row in data["rows"]:
        b, c = row["B"], row["C"]
        if b != c:
            assert b["geometryAttempt"] and c["geometryAttempt"]
        for x in (b, c):
            assert not x["written"] or (x["conserved"] and not x["residual"] and not x["failed"])
            if x["written"] and x["geometryAttempt"]:
                assert x["geometryStrict"] and x["simulation"] == "none"
        assert c["normalized"] == row["A"]["normalized"] == b["normalized"]
    main = data["summary"]["main"]["C"]
    assert main["common"] == 72 and main["faults"] == 204 and main["normal"] == 36
    assert main["locations"] == 360 and main["missing"] == 120
    assert data["summary"]["residual"]["C"]["locations"] == 36


def test_veto_tamper():
    import pytest
    rows = json.loads((HERE/"report.json").read_bytes())["rows"]
    target = next((row for row in rows if row["C"]["written"]), None)
    if target is None:
        assert all(not r["C"]["ok"] for r in rows)
        return
    for key in "BC":
        target[key]["residual"] = 1
    with pytest.raises(ValueError, match="unsafe release"):
        proof_recount.summary(rows)


def test_supplements_do_not_overlap():
    primary = json.loads((HERE/"report.json").read_bytes())
    seen = {r["id"] for r in primary["rows"]}
    for filename in ("peer.json", "strict.json"):
        extra = json.loads((HERE/filename).read_bytes())
        keys = {r["id"] for r in extra["rows"]}
        assert keys and len(keys) == len(extra["rows"]) and not (keys & seen)
        assert set(extra["excluded"]) <= seen
        seen.update(keys)
        challenge = HERE.parents[1]/"scripts/challenge_proof09.py"
        assert extra["code"] == sha256(challenge.read_bytes().replace(b"\r\n",b"\n")).hexdigest()
        rows = extra["rows"]
        parts = dict(all=rows, triple=[x for x in rows if len(x["truth"])==3],
                     strict=[x for x in rows if x["templateFree"]])
        for group, cases in parts.items():
            for k in "ABC":
                assert proof_recount.group_stats(cases, k) == extra["metrics"][group][k]
        if filename == "peer.json":
            assert all(v==primary["contracts"][k] for k,v in extra["contracts"].items())
            assert len(rows) == 14 and len(extra["excluded"]) == 7
            assert all(x["noPeer"] and not x["templateFree"] and len(x["truth"])==3 for x in rows)
        else:
            sources = json.loads((HERE/"sources/supplement.json").read_bytes())
            assert {r["id"] for r in sources} == set(extra["contracts"]) == {"strict","strict2"}
            for source in sources:
                code = source["id"]
                assert extra["contracts"][code]["revision"] == source["commit"]
                assert extra["contracts"][code]["assembly"] == source["assembly"]["sha256"]
                assert source["commit"] not in {c["revision"] for c in primary["contracts"].values()}
                strict = [r for r in parts["strict"] if r["board"] == code]
                assert sorted(x["kind"] for x in strict) == ["lost","lost-common-open","lost-value-open"]
                assert len({t for x in strict for t in x["truth"] if t.startswith("lost:")}) == 1
