"""No new holdout data. Exercise the recount with the old report and fabricated fields."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import sys

import pytest

HERE = Path(__file__).resolve().parent
spec = spec_from_file_location("independent_recount", HERE / "independent.py")
counter = module_from_spec(spec)
spec.loader.exec_module(counter)


def old_report(enrich=False):
    data = json.loads((HERE.parent / "roles09/report.json").read_bytes())
    if enrich:
        for r in data["rows"]:
            r.update(inspections=dict(before=[], after=[]), scanSites=[], cross=[], joint=[])
    return data


def test_previous_recount_and_distinct_sites():
    d = counter.recompute(old_report())
    assert "nine" not in d and "eight" not in d
    assert d["fees"]["total"]["calls"] == 959 and d["fees"]["total"]["usd"] == "6.44321000"
    assert d["fees"]["main"]["usd"] == "5.39149400"
    a = d["all"]
    assert a["main"]["new"]["correct"] == 219
    assert a["main"]["old"]["fp"] == 3 and a["main"]["new"]["fp"] == 6
    common = a["main"]["new"]["byType"]["common"]
    assert (common["total"], common["located"], common["pct"]) == (72, 64, 88.8889)
    assert common["reported"] == sum(x.startswith("common:") for r in old_report()["rows"]
                                     if r["group"] == "main" for x in r["new"])
    assert a["residual"]["old"]["located"] == 31 and a["residual"]["new"]["located"] == 31
    assert a["residual"]["new"]["byType"]["lost"]["located"] == 7
    assert a["triple"]["new"]["allSites"] == 25 and a["triple"]["new"]["ok"] == 2
    assert a["triple"]["new"]["pct"]["falsePositive"] is None
    assert a["noPeer"]["new"]["ok"] == 3 and a["noPeer"]["sites"]["new"]["everRestored"] == 1
    assert a["strictPeer"]["sites"]["distinct"] == 2
    changes = a["main"]["paired"]
    assert changes["ok"]["both"] == 45 and changes["ok"]["oldOnly"] == 2
    assert changes["ok"]["newOnly"] == 3 and changes["bad"]["newOnly"] == 0
    assert changes["located"]["newOnly"] - changes["located"]["oldOnly"] == 2


def test_simulated_extensions_and_filters(tmp_path, monkeypatch):
    inp, out = tmp_path / "synthetic.json", tmp_path / "summary.json"
    inp.write_text(json.dumps(old_report(enrich=True)), encoding="utf8")
    monkeypatch.setattr(sys, "argv", ["independent.py", str(inp), "--out", str(out)])
    counter.main()
    data = json.loads(out.read_bytes())
    for key, n in (("all", 12), ("nine", 9), ("eight", 8)):
        assert data[key]["main"]["new"]["n"] == 20 * n
        assert data[key]["main"]["new"]["total"] == 30 * n
        assert data[key]["triple"]["old"]["n"] == 4 * n
        assert data[key]["residual"]["new"]["faults"] == 3 * n
        assert len(data[key]["byBoard"]) == n
        assert not set(data[key].get("excluded", [])) & set(data[key]["byBoard"])
    with pytest.raises(FileExistsError):
        counter.main()


@pytest.mark.parametrize("field", ["duplicate", "bill", "usage", "distribution", "summary",
                                   "receipt", "remnant", "union", "misrepair", "missing"])
def test_reject_corruption(field):
    d = old_report(enrich=True)
    x = d["rows"][0]
    if field == "duplicate":
        d["rows"][1]["id"] = x["id"]
    elif field == "bill":
        x["bill"] = "0.0001"
    elif field == "usage":
        x["usage"]["first"]["reasoning"] += x["usage"]["first"]["completion"] + 1
    elif field == "distribution":
        x["group"] = "typo"
    elif field == "summary":
        del d["summary"]["main"]["old"]["fp"]
    elif field == "receipt":
        del x["usage"]["probe"]
    elif field == "remnant":
        next(r for r in d["rows"] if r["candidate"]["written"])["inspections"]["after"] = [dict(block=True)]
    elif field == "union":
        x["probe"].append("lost:R12345678")
    elif field == "misrepair":
        d["summary"]["main"]["final"]["bad"] = 0
    elif field == "missing":
        x["scanSites"] = ["lost:C123456"]
    with pytest.raises(ValueError):
        counter.recompute(d)


def test_price_cache_and_reasoning():
    usage = dict(prompt=1000, cached=200, write=100, completion=80, reasoning=55)
    synthetic = dict(id="x", usage=dict(first=usage, probe=usage), bill="0.00494000", priorCandidate=False,
                     shared=False, masked=False, options=False, candidate=dict(written=False), group="main")
    cost = counter.fees([synthetic], counter.RATES)
    assert cost["total"]["usd"] == synthetic["bill"]
