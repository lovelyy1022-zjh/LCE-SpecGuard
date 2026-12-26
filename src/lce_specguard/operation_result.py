"""One user-facing receipt for constrained live reviews. No access to the editor."""

from .trusted_report import detect_claims


def _count(value):
    return value if type(value) is int and value >= 0 else None


def describe(execution, model_followup=None, *, rollback_after_verify=None):
    """Interpret LiveSource.execute_plan's result; the model cannot attest to a write."""
    ex = execution if isinstance(execution, dict) else {}
    advice = model_followup if isinstance(model_followup, dict) else {}
    status = ex.get("status")
    rb = ex.get("rollback")
    rb = rb if isinstance(rb, dict) else {}
    checks = ex.get("successChecks")
    checks = checks if isinstance(checks, dict) else {}
    v = ex.get("verification")
    v = v if isinstance(v, dict) else {}
    attempted = ex.get("executed")
    count = _count(ex.get("applied"))
    messages, conflicts = [], []
    if attempted is False and not count and status in (None, "REJECTED"):
        count = 0
        messages.append("写入前已停止，未执行写入。")
    elif attempted is True and count and checks.get("appliedCountMatches") is True:
        messages.append(f"已写入 {count} 项。")
    elif attempted is True and count == 0:
        messages.append("已调用写接口，完成 0 项，需核对是否有部分改动。")
    else:
        count = None
        messages.append("实际写入数量未确认。")
    verified = checks.get("verificationPassed")
    errors, warnings = _count(v.get("ercErrorCount")), _count(v.get("warningCount"))
    if errors is not None and warnings is not None:
        messages.append(f"ERC 有 {errors} 个错误、{warnings} 条警告。")
    if v.get("gatePassed") is False:
        messages.append("ERC 原始门禁未通过。")
    if verified is False:
        messages.append("修复复验未通过。")
    recovered = reason = None
    if status == "ROLLED_BACK":
        if rb.get("verified") is False or rb.get("consistent") is False or rb.get("differences"):
            recovered = False
        elif (rb.get("verified") is True and rb.get("consistent") is True
              and rb.get("differences") == [] and not ex.get("manualReviewRequired")
              and ex.get("recoveryUnknown") is False and checks.get("rollbackNoDifferences") is True):
            recovered = True
        reason = "unknown"
        if verified is False:
            reason = "verification_failed"
            messages.append("因复验失败触发撤销。")
        elif verified is True and rollback_after_verify is True and ex.get("actionExecuted") is True:
            reason = "policy"
            messages.append("验证后按预设策略撤销。")
        else:
            messages.append("记录显示已撤销，原因未确认。")
        messages.append("已核对恢复一致。" if recovered else "恢复一致性未确认，请人工复核。")
    elif status == "MANUAL_REVIEW" or ex.get("manualReviewRequired"):
        messages.append("恢复状态需人工核对。")
    elif status == "COMMITTED":
        messages.append("事务记录为已提交。")
    elif attempted is True:
        messages.append("事务终态未确认，请人工复核。")

    claims = detect_claims(advice.get("summary"))
    if count and claims["deniesWrite"]:
        conflicts.append("模型否认写入，事务记录确认已写入")
    if reason == "policy" and claims["blamesGate"]:
        conflicts.append("模型将预设撤销归因于门禁")
    if claims["claimsSuccess"] and (verified is False or recovered is False or ex.get("ok") is False):
        conflicts.append("模型声称成功，程序未确认成功")

    # This decision ends a one-shot demo only. Never use it to authorize another edit.
    done = bool(count and status == "ROLLED_BACK" and reason == "policy"
                and recovered and verified is True and ex.get("ok") is True
                and ex.get("stopWriting") is False and not ex.get("failedChecks")
                and v.get("semanticRepairVerified") is True and v.get("netlistReadPassed") is True
                and v.get("expectedChangesPassed") is True and errors == 0
                and advice.get("decision") == "finish")
    return dict(summary="".join(messages), appliedCount=count, recoveryConfirmed=recovered,
                rollbackReason=reason, effectiveDecision="finish" if done else "escalate",
                conflicts=conflicts)


def record(report, model_followup=None):
    """Keep the old decision for audit. Only the program supplies the display text."""
    report["modelFollowup"] = model_followup
    receipt = describe(report["execution"], model_followup,
                       rollback_after_verify=report.get("rollbackAfterVerify"))
    report["operationReport"] = receipt
    report["followup"] = {"decision": (model_followup or {}).get("decision", "escalate"),
                          "summary": receipt["summary"],
                          "effectiveDecision": receipt["effectiveDecision"]}
