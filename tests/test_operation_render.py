"""Offline regression coverage for current reports and legacy execution traces."""
from copy import deepcopy
from pathlib import Path

import pytest

from lce_specguard import review_report08, selftest08, trusted_report


def review_with_write():
    review = selftest08._base()["records"]["review"]
    review.update(writable=True, finalized=True, rollbackAfterVerify=True)
    review["execution"].update(
        transactionId="example", applied=1, actionExecuted=True, overallSuccess=True,
        manualReviewRequired=False, stopWriting=False, recoveryUnknown=False,
        successChecks={"verificationPassed": True, "appliedCountMatches": True,
                       "rollbackNoDifferences": True},
        verification={"semanticRepairVerified": True, "ercErrorCount": 0,
                      "gatePassed": False, "warningCount": 23,
                      "netlistReadPassed": True, "expectedChangesPassed": True},
        rollback={"verified": True, "consistent": True, "differences": []},
    )
    return review


@pytest.mark.parametrize("legacy", [True, False])
def test_review_recomputes_decision_and_keeps_model_words(legacy, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import review_display08

    review = review_with_write()
    raw = {"decision": "finish", "summary": "No writes were made."}
    if legacy:
        review["followup"] = raw
    else:
        review["modelFollowup"] = raw
        review["followup"] = {"decision": "finish", "summary": "程序摘要占位"}
        review["operationReport"] = {"summary": "不可信缓存", "appliedCount": 0, "conflicts": []}
    original = deepcopy(review)
    for module in (review_report08, review_display08):
        report = module.build_review_report(review)
        op = report["operationReport"]
        assert op["appliedCount"] == 1
        assert op["recoveryConfirmed"] is True
        assert op["rollbackReason"] == "policy"
        assert report["counts"]["modelSummaryConflicts"] == len(op["conflicts"]) > 0
        assert report["modelFollowup"] == raw
        text = module.render_zh(report)
        assert op["summary"] in text and "冲突" in text
        assert "不可信缓存" not in text and "程序摘要占位" not in text
        assert "只读预检通过（未执行）" not in text
    assert review == original


def test_call_exception_does_not_prove_write_or_recovery():
    review = review_with_write()
    review["execution"] = {"executed": True, "error": "interrupted",
                           "ok": False, "stopWriting": True}
    report = review_report08.build_review_report(review)
    assert report["summary"]["sourceExecuted"] is True
    op = report["operationReport"]
    assert op["appliedCount"] is None and op["recoveryConfirmed"] is not True
    assert op["effectiveDecision"] == "escalate"


def test_snapshot_keeps_read_only_preflight():
    review = selftest08.case_preflight_only()["records"]["review"]
    report = review_report08.build_review_report(review)
    assert not report["summary"]["sourceIsLive"]
    assert report["summary"]["preflightPassed"] == 1
    assert report["operationReport"] is None


def test_failed_verification_takes_priority_over_forced_rollback_mode():
    bundle = selftest08.case_failed_after_execute()
    report = trusted_report.build(bundle)
    assert report["facts"]["permissions"]["rollbackAfterVerify"] is True
    assert report["facts"]["recoveryConfirmed"] is True
    sentences = "\n".join(report["conclusion"]["sentences"])
    assert "验证未通过" in sentences and "验证通过后按该模式撤销" not in sentences
    assert report["counts"]["modelSummaryConflicts"] == 0


@pytest.mark.parametrize("legacy", [True, False])
def test_transaction_reads_raw_model_claims_before_program_summary(legacy):
    bundle = selftest08._base()
    bundle.pop("hostMode")
    rec = bundle["records"]
    rec["review"]["rollbackAfterVerify"] = True
    raw = {"summary": "Rolled back because the gate passed was false. No writes were made."}
    if legacy:
        rec["copyReport"]["followup"] = raw
    else:
        rec["review"]["modelFollowup"] = raw
        rec["review"]["followup"] = {"summary": "已回滚"}
    report = trusted_report.build(bundle)
    assert report["model"]["summary"] == raw["summary"]
    assert report["counts"]["modelSummaryConflicts"] == 2
    assert report["facts"]["executed"] is True
    assert report["facts"]["appliedCount"] == 1


def test_malformed_counts_do_not_confirm_writes():
    bundle = selftest08._base()
    for invalid in (True, -1, 0.5, "1"):
        bundle["records"]["transaction"]["execution"]["appliedCount"] = invalid
        assert trusted_report.build(bundle)["facts"]["executed"] is None


def test_policy_conflict_and_unverified_state_do_not_prove_rollback_reason():
    bundle = selftest08._base()
    rec = bundle["records"]
    rec["transaction"]["rollbackAfterVerify"] = False
    rec["review"]["rollbackAfterVerify"] = True
    report = trusted_report.build(bundle)
    assert report["counts"]["structuredConflicts"] > 0
    assert "验证通过后按该模式撤销" not in trusted_report.render_zh(report)
    rec["transaction"].pop("rollbackAfterVerify")
    rec["verification"]["passed"] = None
    assert "撤销原因未知" in trusted_report.render_zh(trusted_report.build(bundle))


@pytest.mark.parametrize("status", ["MANUAL_REVIEW", "COMMITTED", "VERIFYING"])
def test_only_rolled_back_can_confirm_recovery(status):
    bundle = selftest08._base()
    bundle["records"]["transaction"]["status"] = status
    report = trusted_report.build(bundle)
    assert report["facts"]["recoveryConfirmed"] is None
    assert report["counts"]["structuredConflicts"] > 0


def test_another_reviews_policy_cannot_explain_the_transaction():
    bundle = selftest08._base()
    bundle["records"]["review"]["execution"]["transactionId"] = "different-id"
    report = trusted_report.build(bundle)
    assert report["facts"]["attributionConfirmed"] is False
    assert report["facts"]["executed"] is None
    assert "验证通过后按该模式撤销" not in trusted_report.render_zh(report)


def test_gate_measurement_and_no_retained_patch_are_not_claims_of_causation_or_no_write():
    claims = trusted_report.detect_claims("GatePassed=false. No writes were retained.")
    assert not claims["blamesGate"] and not claims["deniesWrite"]
    assert not trusted_report.detect_claims("Verification was unsuccessful.")["claimsSuccess"]
    assert trusted_report.detect_claims("由于门禁未通过，执行回滚。")["blamesGate"]
