"""Reconcile published decisions, missing-site diagnostics and hashes offline."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D))
from recount_delta import summary


def test_published_blind_evaluation():
    ledger = json.loads((D/"report.json").read_bytes())
    diagnostic = json.loads((D/"gaps.json").read_bytes())
    assert summary(ledger)["postScore"]
    assert ledger["seal"] == diagnostic["seal"]
    for name, expected in {**ledger["source"], **ledger["rules"]["files"]}.items():
        content = (D/name).read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(content).hexdigest() == expected, name
    missing = {r["id"]:r for r in ledger["rows"] if r["group"]=="main" and
               any(s.startswith("lost:") for s in r["truth"])}
    rows = diagnostic["rows"]
    assert len(rows) == len(missing) == 120
    assert set(missing) == {r["id"] for r in rows}
    for r in rows:
        entry = missing[r["id"]]
        assert r["C"]["complete"] == entry["C"]["ok"]
        assert r["C"]["released"] == entry["C"]["written"]
        for arm in "ABC":
            assert r[arm]["caseOK"] == entry[arm]["previewOK"]
            assert not r[arm]["caseOK"] or r[arm]["both"]
    for name, group in diagnostic["groups"].items():
        selected = [r for r in rows if name in r["groups"]]
        assert group["n"] == len(selected)
        for arm in "ABC":
            totals = Counter()
            for r in selected:
                totals.update(r[arm])
            assert dict(totals) == group[arm]

def test_supplement_and_local_file_inventory():
    ledger=json.loads((D/"report.json").read_bytes())
    evidence=json.loads((D/"challenge.json").read_bytes())
    partial=json.loads((D/"local.json").read_bytes())
    assert evidence["source"]==partial["seal"]==ledger["seal"]
    body=(D/"publish_challenge.py").read_bytes().replace(b"\r\n",b"\n")
    assert hashlib.sha256(body).hexdigest()==evidence["code"]
    t=evidence["totals"]
    variants=Counter((r["board"],r["ref"]) for r in evidence["rows"])
    assert len(evidence["rows"])==t["cases"]==2*t["positions"] and set(variants.values())=={2}
    assert t["distinctInputs"]==len({r["sha"] for r in evidence["rows"]})
    for r in evidence["rows"]:
        assert not r["corrected"] or r["attempted"] and r["matches"]
        assert not r["single"] or r["exact"]
    for key in ("single","exact","flag","matches","attempted","corrected","otherAlerts"):
        assert t[key]==sum(r[key] for r in evidence["rows"])
    main={r["id"]:r for r in ledger["rows"] if r["group"]=="main" and r["local"]}
    assert set(main)=={r["id"] for r in partial["rows"]}
    for row in partial["rows"]:
        rec=main[row["id"]]
        assert set(row["matched"])|set(row["extra"])==set(rec["local"])
        assert set(rec["truth"])-set(row["matched"])==set(row["missing"])
        assert not set(row["matched"])&set(row["extra"])
    assert sum(len(row["matched"]) for row in partial["rows"])==partial["summary"].get("matched",0)
