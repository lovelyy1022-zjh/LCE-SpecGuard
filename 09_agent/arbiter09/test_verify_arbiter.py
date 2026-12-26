"""Only the prior public report and synthetic arbitration/billing cases are used."""
from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import sys

import pytest

HERE = Path(__file__).resolve().parent
spec = spec_from_file_location("arbiter_recount", HERE / "verify_arbiter.py")
m = module_from_spec(spec)
spec.loader.exec_module(m)


def sample():
    d = json.loads((HERE.parent / "rescan09" / "report.json").read_bytes())
    for row in d["rows"]:
        earlier = row["candidate"] if row["shared"] else row["control"]
        row.update(previousCandidate=dict(earlier, written=row["priorCandidate"]),
                   rawAccepted=row["final"]["written"], dissent=[], initialStop=row["blocked"],
                   templateFree=row["strictPeer"] and row["noClass"], hiddenValue=row["fixed"],
                   wide={}, batches=[], iterations=[])
    rows = [r for r in d["rows"] if r["group"] == "main"]
    groups = {k: [r for r in rows if r[k]] for k in ("common", "templateFree", "strictPeer", "noPeer", "missing")}
    groups.update(gate=rows, triple=[r for r in rows if len(r["truth"]) == 3])
    d["arbitration"] = {}
    for key, subset in groups.items():
        d["arbitration"][key] = {}
        for label, (proposal, decision) in m.STAGES.items():
            eligible = [r for r in subset if r[proposal]["written"]]
            valid = [r for r in eligible if r[proposal]["ok"] and r["truth"]]
            invalid = [r for r in eligible if not r[proposal]["ok"]]
            released = [r for r in eligible if (r[decision] if label == "raw" else r[decision]["written"])]
            d["arbitration"][key][label] = dict(candidates=len(eligible), correct=len(valid),
                invalid=len(invalid), wronglyRejected=sum(r not in released for r in valid),
                wronglyReleased=sum(r in released for r in invalid))
    return d


def test_old_report_with_synthetic_labels(tmp_path, monkeypatch):
    data = sample()
    path, dest = tmp_path / "before.json", tmp_path / "independent.json"
    path.write_text(json.dumps(data), encoding="utf8")
    monkeypatch.setattr(sys, "argv", ["verify_arbiter.py", str(path), "--out", str(dest)])
    m.main()
    out = json.loads(dest.read_bytes())
    assert out["fees"]["total"] == data["summary"]["costs"]["total"]
    assert out["all"]["triple"]["new"]["ok"] == data["summary"]["triple"]["final"]["ok"]
    assert out["arbitration"]["gate"]["raw"] == out["arbitration"]["gate"]["new"]
    assert not out["arbitration"]["gate"]["pairs"]["rawToFinal"]["correct"]["afterOnly"]
    with pytest.raises(FileExistsError):
        m.main()


def test_three_gates_and_matched_counterfactual():
    good = dict(written=True, ok=True)
    bad = dict(written=True, ok=False)
    denied = dict(written=False, ok=False)
    rows = [dict(id="a", truth=["lost:R1"], previousCandidate=good, control=denied, candidate=good,
                 rawAccepted=False, final=good),
            dict(id="b", truth=["lost:R2"], previousCandidate=good, control=good, candidate=bad,
                 rawAccepted=False, final=bad),
            dict(id="c", truth=["lost:C1"], previousCandidate=bad, control=bad, candidate=good,
                 rawAccepted=False, final=denied)]
    d = m.arbitration(rows)
    assert [d[k]["falseRejectPct"] for k in ("control", "raw", "new")] == [50.0, 100.0, 50.0]
    assert d["new"]["wronglyReleased"] == 1
    assert d["pairs"]["rawToFinal"]["correct"]["afterOnly"] == ["a"]
    assert d["pairs"]["rawToFinal"]["bad"]["afterOnly"] == ["b"]
    assert d["pairs"]["controlToFinal"]["falseReject"]["beforeOnly"] == ["a"]
    assert m.arbitration([])["raw"]["falseRejectPct"] is None


def test_multiple_board_passes_and_usage():
    row = dict(id="a", masked=False, options=False, priorCandidate=False, candidate=dict(written=False),
               shared=False, group="main", bill="0.00988000", wide={"R1": True}, batches=[
                   dict(stage="board00", targets=["R1"], returned=1, valid=["R1"]),
                   dict(stage="board01", targets=["C1"], returned=1, valid=[])])
    row["usage"] = {s: dict(prompt=1000, cached=200, write=100, completion=80, reasoning=55)
                    for s in ("first", "probe", "board00", "board01")}
    fees, masks = m.accounting([row], m.base.RATES)
    assert masks == dict(targets=2, returned=2, valid=1)
    assert fees["total"]["usd"] == "0.00988000"
    assert fees["wholeBoard"]["usd"] == "0.00494000"
    assert fees["board01"]["usd"] == "0.00247000"
    collision = deepcopy(row)
    collision["batches"][1]["targets"] = ["R1"]
    with pytest.raises(ValueError, match="mask collision"):
        m.accounting([collision], m.base.RATES)
    del row["usage"]["board01"]
    with pytest.raises(ValueError, match="coverage"):
        m.accounting([row], m.base.RATES)


@pytest.mark.parametrize("name", ["gate", "bill", "override", "hidden", "template", "prior"])
def test_reject_corruption(name):
    d = sample()
    r = next(x for x in d["rows"] if x["final"]["written"])
    if name == "gate":
        d["arbitration"]["gate"]["control"]["wronglyRejected"] += 1
    elif name == "bill":
        r["bill"] = "15"
    elif name == "override":
        r["rawAccepted"] = False
        r["dissent"] = [dict(cleared=False)]
    elif name == "hidden":
        next(x for x in d["rows"] if x["noPeer"])["hiddenValue"] = True
    elif name == "template":
        r["templateFree"] = not r["templateFree"]
    elif name == "prior":
        r["previousCandidate"]["written"] = not r["priorCandidate"]
    with pytest.raises(ValueError):
        m.recount(d)
