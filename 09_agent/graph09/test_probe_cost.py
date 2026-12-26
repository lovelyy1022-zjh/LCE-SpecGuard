"""Synthetic billing fields only."""
from decimal import Decimal
import json

import pytest

from probe_cost import estimate


def sample(n=2):
    replies = {f"g{i//2+1:02d}{'ab'[i%2]}": dict(prompt_tokens=101, completion_tokens=9)
               for i in range(n)}
    return dict(mode="external", complete=True, usageKnown=True, requests=n, pairs=n//2,
                attempted=n, maxCompletionTokens=128*n, responses=replies,
                promptTokens=101*n, completionTokens=9*n)


def test_decimal_and_full_projection(tmp_path):
    path = tmp_path / "report.json"
    path.write_text(json.dumps(sample()), encoding="utf8")
    cost = estimate(path, "0.1", "0.2", "1.5")
    assert Decimal(cost["estimatedSpentUSD"]) == Decimal("0.0000357")
    assert Decimal(cost["projected48USD"]) == Decimal("0.0008568")
    assert Decimal(cost["remainingUSD"]) == Decimal("0.0008211")
    full = estimate(sample(48), 0.1, 0.2, 1.5)
    assert Decimal(full["estimatedSpentUSD"]) == Decimal(cost["projected48USD"])
    assert Decimal(full["remainingUSD"]) == 0
    path.write_text('{"requests":2,"requests":2}', encoding="utf8")
    with pytest.raises(ValueError):
        estimate(path, 1, 1)


@pytest.mark.parametrize("successful", [0, 1])
def test_unknown_charges(successful):
    report = sample()
    report.update(complete=False, usageKnown=False, attempted=successful + 1,
                  responses=dict(list(report["responses"].items())[:successful]),
                  promptTokens=101*successful, completionTokens=9*successful)
    cost = estimate(report, 1, 1)
    assert not cost["usageKnown"]
    assert Decimal(cost["recordedUSD"]) == Decimal("0.00011") * successful
    assert cost["estimatedSpentUSD"] is cost["projected48USD"] is cost["remainingUSD"] is None


@pytest.mark.parametrize("field,bad", [
    ("mode", "offline-plan"), ("attempted", 0), ("attempted", 1), ("usageKnown", False),
    ("complete", 1), ("requests", 50), ("pairs", True), ("promptTokens", -1),
    ("promptTokens", 202.0), ("completionTokens", 5), ("responses", []),
    ("maxCompletionTokens", 17)])
def test_inconsistent(field, bad):
    with pytest.raises(ValueError):
        estimate(dict(sample(), **{field: bad}), 1, 1)


@pytest.mark.parametrize("bad", ["NaN", "-Infinity", -1, "1e999999", None, True, ""])
def test_bad_rate(bad):
    with pytest.raises(ValueError):
        estimate(sample(), bad, 1)
    with pytest.raises(ValueError):
        estimate(sample(), 1, bad)
    with pytest.raises(ValueError):
        estimate(sample(), 1, 1, bad)


def test_zero():
    assert Decimal(estimate(sample(), 0, 0)["estimatedSpentUSD"]) == 0
    with pytest.raises(ValueError):
        estimate(sample(), 1, 1, 0)


def test_reused_probe_counted_once():
    report = dict(sample(48), suite="graph", reusedRequests=2, newAttempts=46,
                  plannedNewRequests=46, maxNewCompletionTokens=46*128)
    result = estimate(report, 1, 1)
    assert result["reusedRequests"] == 2 and result["recordedCalls"] == 48
    assert Decimal(result["recordedUSD"]) == Decimal("0.00528")
    assert result["estimatedSpentUSD"] == result["projected48USD"]
    assert result["remainingUSD"] == "0"
    with pytest.raises(ValueError):
        estimate(dict(report, newAttempts=48), 1, 1)
