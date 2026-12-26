"""Re-evaluate the categorical evidence. No runtime, credential, or network needed."""
from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
import json

import pytest

import compare72 as cmp


def test_public_scoring_and_metering():
    data = cmp.read(cmp.DATA)
    assert data["qwenDigests"] == cmp.MODELS and data["qwenOptions"] == cmp.OPTIONS
    result = cmp.replay(data)
    assert result == data["summary"]
    cost = result["cost"]
    for combined, a, b in [("graph48", "firstTwo", "remaining46"),
                           ("full72", "firstTwo", "new70"),
                           ("full72", "graph48", "missing24")]:
        for field in ("promptTokens", "completionTokens", "calls", "usd"):
            assert Decimal(cost[combined][field]) == Decimal(cost[a][field]) + Decimal(cost[b][field])
    for model in cmp.NAMES:
        graph, tasks = result["graph"][model], result["missing"][model]["byTask"]
        assert graph["n"] == 48 and graph["normal"] == graph["defects"] == 24
        assert tasks["multi"]["positives"] == tasks["multi"]["negatives"] == 6
        assert tasks["missing"]["unique"]["n"] == tasks["missing"]["defer"]["n"] == 6
        assert "falsePositiveRate" not in tasks["missing"]


def test_replay_rejects_misaligned_inputs():
    data = cmp.read(cmp.DATA)
    for how in ("order", "prompt", "choice", "meter", "answers"):
        altered = deepcopy(data)
        g = altered["suites"]["graph"]
        if how == "order":
            g["order"].reverse()
        elif how == "prompt":
            g["questionsSHA256"] = "revised"
        elif how == "choice":
            g["choices"][cmp.LUNA][0] = "0x99"
        elif how == "meter":
            g["lunaUsage"].pop()
        else:
            g["choices"][cmp.LUNA].pop()
        with pytest.raises(ValueError):
            cmp.replay(altered)


@pytest.mark.parametrize("pair", [[0,1], [True,1], [1,-1], [4,129], [5.0,12], [272001,1]])
def test_reject_nonstandard_meter(pair):
    with pytest.raises(ValueError):
        cmp.cost([pair])


def test_rate_and_reuse():
    g = [[191,15],[192,15]] + [[192,14]] * 46
    m = [[206,13]] * 24
    bill = cmp.charges(g, m)
    assert bill["firstTwo"]["usd"] == "0.0000533"
    assert bill["new70"] == cmp.cost(g[2:] + m)
    assert bill["full72"] == cmp.cost(g + m)


def test_nonstandard_receipt_cannot_use_short_standard_price():
    jobs = [{"case": "g14a"}]
    body = json.dumps({"model": cmp.LUNA}).encode()
    receipt = dict(order=1, case="g14a", httpStatus=200, finishReason="stop",
                   cached_tokens=0, cache_write_tokens=0, reasoning_tokens=0,
                   tier="default", prompt_tokens=71, completion_tokens=11, total_tokens=82,
                   payloadSHA256=sha256(body).hexdigest())
    cmp.check_usage([receipt], jobs, [body], False)
    for key, changed in [("tier","fast"), ("cached_tokens",12), ("cache_write_tokens",45),
                         ("httpStatus",429), ("total_tokens",83), ("case","g14b"),
                         ("payloadSHA256","changed"), ("finishReason","length")]:
        with pytest.raises(ValueError):
            cmp.check_usage([{**receipt, key:changed}], jobs, [body], False)


def test_offline_review():
    from bs4 import BeautifulSoup
    from review72 import render
    view = BeautifulSoup(render(cmp.read(cmp.DATA)), "html.parser")
    rows = view.select("details")
    assert len(rows) == 72 and len(view.select("table")) == 3
    assert len(view.select("details[data-kind=ce]")) == 16
    assert len(view.select("details[data-kind=multi]")) == 12
    assert len(view.select("details[data-flags~=residual]")) == 6
    assert all(len(row.select("summary span")) == 4 and row.select_one(".body p") for row in rows)
    assert not view.select("[src], [href]") and "@@" not in view.get_text()
    assert "4000 mV" in rows[-1].get_text() and "独立支路仍不合格" in rows[-1].get_text()
