"""Synthetic paired release rows only. No file, label, receipt or model access."""
import json
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest

spec = spec_from_file_location("tested_scorecard", Path(__file__).with_name("scorecard.py"))
card = module_from_spec(spec)
spec.loader.exec_module(card)


def cohort():
    rows = []
    kinds = ("clean notation order value open common common lost lost lost lost common-open "
             "common-value open-open lost-open lost-value lost-value-open lost-value-open "
             "lost-common-open lost-common-open").split()
    for board in range(12):
        for index, kind in enumerate(kinds + ["clean", "open", "common", "lost"]):
            clean = kind in ("clean", "notation", "order")
            truth = [] if clean else [
                f"{k}:R{10 * index + j + 1}" + (".2" if k == "open" else "")
                for j, k in enumerate(kind.split("-"))]
            lost = "lost" in kind
            empty = dict(written=False, ok=False, strict=False)
            rows.append(dict(id=f"test-{board:02}-{index:02}", board=f"b{board}", kind=kind,
                             group="main" if index < 20 else "residual",
                             truth=truth, old=[], new=[], probe=[], recheck=[],
                             control=empty.copy(), final=empty.copy(), missing=lost,
                             common="common" in kind, fixed=lost and board == 0,
                             unique=lost and board != 1, isolated=lost and board == 2))
    return rows


def test_denominators_and_order():
    rows = cohort()
    result = card.summarize(rows)
    assert json.loads(json.dumps(result)) == card.summarize(reversed(rows))
    for group, n in (("main", 240), ("single", 96), ("multi", 108), ("triple", 48),
                     ("missing", 120), ("unique", 110), ("generic", 110),
                     ("genericUnique", 100), ("isolated", 10), ("residual", 48)):
        assert result[group]["new"]["n"] == n
    assert result["main"]["new"]["correct"] == 36
    assert result["main"]["new"]["total"] == 360
    assert result["byBoard"]["b2"]["new"]["faults"] == 17
    assert result["tripleByBoard"]["b1"]["old"]["total"] == 12
    assert result["byKind"]["lost-common-open"]["old"]["faults"] == 24
    assert not result["mainChanges"]


def test_joint_sites_not_alerts_or_repairs():
    rows = cohort()
    a, b, c, d = rows[16:20]
    a["new"] = [*a["truth"], "open:C900.2", "open:C900.2"]
    b["new"] = b["truth"][:2] + [b["truth"][2].replace(".2", ".1")]
    c["new"] = list(c["truth"])
    d["new"] = [d["truth"][1].replace("common:", "value:")]
    a["final"] = dict(written=True, ok=True, strict=False)
    b["final"] = dict(written=True, ok=False, strict=False)
    c["final"] = dict(written=True, ok=False, strict=False, restored=True)
    table = card.summarize(rows)["triple"]
    new = table["new"]
    assert (new["detected"], new["allSites"], new["exact"], new["located"]) == (4, 2, 1, 8)
    assert new["reported"] == 11
    assert new["byType"]["lost"] == dict(located=3, total=48)
    assert new["byType"]["open"] == dict(located=2, total=48)
    assert new["byType"]["eitherValue"] == dict(located=3, total=48)
    assert new["byType"]["common"] == dict(located=1, total=24)
    assert table["final"]["ok"] == table["final"]["restored"] == 1
    assert table["final"]["bad"] == 2
    assert table["final"]["allSitesAndOk"] == 1
    assert table["final"]["exactAndOk"] == 0


def test_normal_and_residual_do_not_inflate_success():
    rows = cohort()
    rows[0]["new"] = ["lost:R3"]
    rows[0]["final"] = dict(written=True, ok=True, strict=True)
    rows[1]["final"] = dict(written=True, ok=False, strict=False)
    rows[21]["probe"] = ["open:R90.1"]
    rows[21]["recheck"] = [*rows[21]["probe"], *rows[21]["truth"]]
    result = card.summarize(rows)
    assert result["main"]["new"]["fp"] == 1
    release = result["main"]["final"]
    assert release["normalWrites"] == 2 and release["bad"] == release["normalBad"] == 1
    assert release["strict"] == release["ok"] == 0
    assert result["residual"]["probe"]["detected"] == 1
    assert result["residual"]["probe"]["located"] == 0
    assert result["residual"]["recheck"]["located"] == 1
    assert result["residual"]["recheck"]["exact"] == 0
    assert result["main"]["recheck"]["located"] == 0


def test_paired_gains_losses_and_equal_count_replacement():
    rows = cohort()
    rows[3]["control"] = dict(written=True, ok=True, strict=True)
    rows[4]["final"] = dict(written=True, ok=True, strict=False)
    rows[3]["old"] = list(rows[3]["truth"])
    rows[4]["new"] = list(rows[4]["truth"])
    rows[5]["old"], rows[5]["new"] = ["common:R2"], ["common:R3"]
    report = card.summarize(rows)
    assert report["main"]["paired"]["ok"] == dict(n=204, both=0, neither=202,
                                                   beforeOnly=1, afterOnly=1)
    assert report["main"]["paired"]["located"]["n"] == 360
    assert [r["id"] for r in report["mainChanges"]] == [r["id"] for r in rows[3:6]]


@pytest.mark.parametrize("mutate", [
    lambda rows: rows.pop(),
    lambda rows: rows[3].update(id=rows[2]["id"]),
    lambda rows: rows[3].update(group="residual"),
    lambda rows: rows[3].update(missing=True),
    lambda rows: rows[3]["control"].update(ok=True),
    lambda rows: rows[5]["control"].update(written=True),
    lambda rows: rows[17]["truth"].__setitem__(0, rows[16]["truth"][0]),
    lambda rows: rows[17]["truth"].__setitem__(2, "open:R5"),
    lambda rows: rows[17]["truth"].__setitem__(2, "open:R171.1"),
    lambda rows: rows[17]["truth"].__setitem__(1, "common:C1"),
    lambda rows: rows[15].pop("new"),
])
def test_reject_inconsistent_rows(mutate):
    rows = cohort()
    mutate(rows)
    with pytest.raises(ValueError):
        card.summarize(rows)
