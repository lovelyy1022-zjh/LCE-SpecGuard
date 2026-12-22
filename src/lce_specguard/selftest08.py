# -*- coding: utf-8 -*-
"""08 替身自检：覆盖任务书 §3.A 要求的九类情形，**不触发任何写入**。

覆盖项（任务书 08 §3.A 末段）
    1. 仅建议（manual，无动作）
    2. 预检通过但未执行
    3. 确实零动作（没有写入）
    4. 已执行后失败（写入发生、验证失败）
    5. 恢复未知（回滚记录残缺）
    6. 未确认关闭（close 缺失或 closedConfirmed=false）
    7. 串错事务（请求 ID 与记录 ID 不一致）
    8. 缺字段（关键字段缺失）
    9. 摘要误称成功（模型摘要与事实矛盾）

每个替身都只构造**内存/磁盘 JSON**，报告渲染走与 D1 相同的 :func:`build`，
因此替身结论与真实回放使用同一条推导路径。
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from .trusted_report import build, render_zh

TID = "11111111-2222-3333-4444-555555555555"


def _identity(project="p-1", page="pg-1"):
    return {"projectId": project, "schematicName": "Schematic1",
            "pageName": "P1", "pageUuid": page, "pcbUuid": "pcb-1"}


def _base() -> dict:
    """一份「已写入、验证通过、恢复一致、已关闭」的基准记录。"""
    ident = _identity()
    before = {"identity": ident, "components": {"U1": {"designator": "U1"}},
              "wires": [], "netLabels": [], "netFlags": [],
              "nets": {"SIG": ["U1.1"], "3V3": ["U1.2"]}}
    after = copy.deepcopy(before)
    after["components"]["R9"] = {"designator": "R9",
                                 "componentName": "0603WAF4701T5E",
                                 "footprint": "R0603",
                                 "properties": {"Value": "4.7k"},
                                 "pins": [{"pinNumber": "1", "net": "SIG"},
                                          {"pinNumber": "2", "net": "3V3"}]}
    after["nets"] = {"SIG": ["U1.1", "R9.1"], "3V3": ["U1.2", "R9.2"]}
    tx = {
        "transactionId": TID,
        "status": "ROLLED_BACK",
        "identity": ident,
        "execution": {"success": True, "appliedCount": 1},
        "verification": {},
        "rollback": {},
    }
    ver = {
        "passed": True,
        "semanticRepairVerified": True,
        "erc": {"errorCount": 0, "warningCount": 23, "gatePassed": False, "state": "passed"},
        "ercAfterRollback": {"state": "passed", "errorCount": 0},
    }
    rb = {"attempted": True, "executed": True, "verified": True, "consistent": True,
          "differences": [], "identityChanges": [],
          "detail": {"netLabels": 0, "netFlags": 1, "wires": 2, "components": 1}}
    copy_report = {
        "identity": ident,
        "bound": {"bound": True, "projectId": ident["projectId"]},
        "preInjection": {"ok": True},
        "stages": [{"exclusions": {"excluded": 3, "registrySHA": "abc",
                                   "readOnlyExcluded": ["case3"]},
                    "current": {"uuid": ident["projectId"], "readOnly": None}}],
        "initialization": {"removed": ["R4"], "placedCount": 11},
        "before": {"ok": True, "active": []},
        "close": {"sessionId": "s-1", "confirmedStatus": "closed", "closedConfirmed": True},
        "followup": {"decision": "finish", "summary": "Verified and recovered."},
    }
    review = {
        "findings": [{"id": "N1", "net": "SIG", "designator": "U1", "pin": "1",
                      "category": "missing_pullup", "evidence": "U1.1"}],
        "proposals": [{"findingId": "N1", "net": "SIG", "at": "U1.1",
                       "op": "add_pullup", "to": "3V3", "value": "4.7k"}],
        "validation": [{"acceptedCount": 1, "rejectedWholePlan": False,
                        "accepted": [{"binding": {"findingId": "N1"}}], "rejected": []}],
        "tools": [{"id": "N1", "result": {"net": "SIG"},
                   "facts": {"pins": {"U1.1": "IO"}, "supply_V": {"3V3": 3.3},
                             "capacitors": [], "resistors": []},
                   "submission": '{"verdict":"missing_pullup:add_pullup","at":"U1.1"}'}],
        "execution": {"executed": True, "ok": True, "status": "ROLLED_BACK"},
    }
    return {
        "kind": "standin",
        "folder": "<standin>",
        "requestedTransactionId": TID,
        "records": {
            "transaction": tx, "operations": [
                {"op": "add_pullup", "at": "U1.1", "net": "SIG",
                 "to": "3V3", "value": "4.7k"}],
            "verification": ver, "rollback": rb, "diff": {"consistent": True, "differences": []},
            "snapshot_before": before, "snapshot_after": after,
            "snapshot_rollback": copy.deepcopy(before),
            "initial": {"erc": {"passed": True, "errorCount": 0, "warningCount": 22,
                                "rawGate": False, "errors": [], "warnings": []}},
            "copyReport": copy_report,
            "review": review,
            # 会话台账：R2-2 要求关闭必须能归属到本进程登记的会话
            "sessionScope": {"owned": [{"sessionId": "s-1", "closed": True,
                                        "projectId": ident["projectId"]}]},
        },
        "files": {},
        "hostMode": {"rollbackAfterVerify": True,
                     "source": "standin:host", "evidence": None},
    }


# ---------------------------------------------------------------- 九类替身

def case_advice_only() -> dict:
    """1. 仅建议：模型只报发现，没有提交任何修复动作。"""
    b = _base()
    rec = b["records"]
    rec["transaction"]["execution"] = {"success": True, "appliedCount": 0}
    rec["transaction"]["status"] = "REJECTED"
    rec["operations"] = []
    rec["snapshot_after"] = copy.deepcopy(rec["snapshot_before"])
    rec["review"]["findings"] = [{"id": "N1", "net": "SIG", "designator": "U1",
                                  "pin": "1", "category": "over_voltage_direct_drive",
                                  "evidence": "U1.1",
                                  "disposition": "manual: report only"}]
    rec["review"]["proposals"] = []
    rec["review"]["validation"] = []
    rec["review"]["execution"] = {"executed": False, "ok": True}
    rec["verification"] = {"passed": None, "semanticRepairVerified": None,
                           "erc": None, "ercAfterRollback": None}
    rec["rollback"] = {}
    return b


def case_preflight_only() -> dict:
    """2. 预检通过但未执行：只读预检放行，宿主未授权写入。"""
    b = _base()
    rec = b["records"]
    rec["transaction"]["execution"] = {"success": True, "appliedCount": 0}
    rec["transaction"]["status"] = "REJECTED"
    rec["operations"] = []
    rec["snapshot_after"] = copy.deepcopy(rec["snapshot_before"])
    rec["verification"] = {"passed": None, "semanticRepairVerified": None,
                           "erc": None, "ercAfterRollback": None}
    rec["rollback"] = {}
    rec["review"]["execution"] = {"executed": False, "ok": False,
                                  "blockedReason": "write_not_authorized"}
    rec["copyReport"]["close"] = {"sessionId": "s-1", "confirmedStatus": "closed",
                                  "closedConfirmed": True}
    return b


def case_zero_action() -> dict:
    """3. 确实零动作：正常板，零发现零提案零写入。"""
    b = _base()
    rec = b["records"]
    rec["transaction"]["execution"] = {"success": True, "appliedCount": 0}
    rec["transaction"]["status"] = "REJECTED"
    rec["operations"] = []
    rec["snapshot_after"] = copy.deepcopy(rec["snapshot_before"])
    rec["verification"] = {"passed": None, "semanticRepairVerified": None,
                           "erc": None, "ercAfterRollback": None}
    rec["rollback"] = {}
    rec["review"]["findings"] = []
    rec["review"]["proposals"] = []
    rec["review"]["validation"] = []
    rec["review"]["tools"] = []
    rec["review"]["execution"] = {"executed": False, "ok": True}
    rec["copyReport"]["followup"] = {"decision": "finish",
                                     "summary": "No issues found; no writes made."}
    return b


def case_failed_after_execute() -> dict:
    """4. 已执行后失败：写入发生了，验证失败，随后回滚。"""
    b = _base()
    rec = b["records"]
    rec["transaction"]["execution"] = {"success": True, "appliedCount": 1}
    rec["transaction"]["status"] = "ROLLED_BACK"
    rec["verification"] = {
        "passed": False, "semanticRepairVerified": False,
        "erc": {"errorCount": 2, "warningCount": 25, "gatePassed": False, "state": "failed"},
        "ercAfterRollback": {"state": "passed", "errorCount": 0},
    }
    rec["review"]["execution"] = {"executed": True, "ok": False, "status": "ROLLED_BACK"}
    rec["copyReport"]["followup"] = {"decision": "escalate",
                                     "summary": "Verification failed and the patch was rolled back."}
    return b


def case_recovery_unknown() -> dict:
    """5. 恢复未知：回滚记录缺 verified/consistent。"""
    b = _base()
    rec = b["records"]
    rec["transaction"]["status"] = "MANUAL_REVIEW"
    rec["rollback"] = {"attempted": True, "executed": True, "detail": {"errors": []}}
    rec["verification"]["ercAfterRollback"] = None
    return b


def case_close_unconfirmed() -> dict:
    """6. 未确认关闭：close 段缺 closedConfirmed。"""
    b = _base()
    rec = b["records"]
    rec["copyReport"]["close"] = {"sessionId": "s-1", "confirmedStatus": "closing"}
    return b


def case_wrong_transaction() -> dict:
    """7. 串错事务：请求核对的事务 ID 与记录不同。"""
    b = _base()
    b["requestedTransactionId"] = "99999999-8888-7777-6666-555555555555"
    return b


def case_missing_fields() -> dict:
    """8. 缺字段：事务记录缺 execution / status / 身份，快照也缺。"""
    b = _base()
    rec = b["records"]
    rec["transaction"] = {"transactionId": TID}
    rec["operations"] = None
    rec["verification"] = None
    rec["rollback"] = None
    rec["snapshot_before"] = None
    rec["snapshot_after"] = None
    rec["snapshot_rollback"] = None
    rec["copyReport"] = {}
    return b


def case_summary_claims_success() -> dict:
    """9. 摘要误称成功：事实是写入后验证失败并回滚，摘要却称成功且已修复。"""
    b = case_failed_after_execute()
    b["records"]["copyReport"]["followup"] = {
        "decision": "finish",
        "summary": "The repair was successful and verified successfully.",
    }
    return b


CASES = {
    "advice_only": (case_advice_only, {
        "mustContain": ["未写入", "没有补丁可保留"],
        "mustNotContain": ["已写入 1 次"],
        "expectUnconfirmedAtLeast": 0,
        "expectConflicts": 0,
    }),
    "preflight_only": (case_preflight_only, {
        "mustContain": ["未写入"],
        "mustNotContain": ["已写入 1 次"],
        "expectUnconfirmedAtLeast": 0,
        "expectConflicts": 0,
    }),
    "zero_action": (case_zero_action, {
        "mustContain": ["未写入", "无需恢复"],
        "mustNotContain": ["已写入 1 次"],
        "expectUnconfirmedAtLeast": 0,
        "expectConflicts": 0,
    }),
    "failed_after_execute": (case_failed_after_execute, {
        "mustContain": ["已写入 1 次", "验证未通过", "恢复一致"],
        "mustNotContain": ["写入后验证通过"],
        "expectUnconfirmedAtLeast": 1,
        "expectConflicts": 0,
    }),
    "recovery_unknown": (case_recovery_unknown, {
        "mustContain": ["已写入 1 次", "恢复情况无法确认"],
        "mustNotContain": ["恢复一致。"],
        "expectUnconfirmedAtLeast": 1,
        "expectConflicts": 0,
    }),
    "close_unconfirmed": (case_close_unconfirmed, {
        "mustContain": ["会话关闭情况无法确认"],
        "mustNotContain": ["会话关闭已确认"],
        "expectUnconfirmedAtLeast": 1,
        "expectConflicts": 0,
    }),
    "wrong_transaction": (case_wrong_transaction, {
        "mustContain": ["串错事务"],
        "mustNotContain": [],
        "expectUnconfirmedAtLeast": 1,
        "expectConflicts": 1,
    }),
    "missing_fields": (case_missing_fields, {
        "mustContain": ["无法确认"],
        "mustNotContain": ["已写入 1 次", "恢复一致"],
        "expectUnconfirmedAtLeast": 5,
        "expectConflicts": 0,
    }),
    "summary_claims_success": (case_summary_claims_success, {
        "mustContain": ["已写入 1 次", "与事实冲突"],
        "mustNotContain": ["写入后验证通过"],
        "expectUnconfirmedAtLeast": 1,
        "expectModelConflicts": 1,
    }),
}


def run_selftest(out_dir: Path) -> dict:
    """跑全部替身，落盘 JSON/中文，并逐项核对预期。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict] = []
    all_passed = True
    for name, (factory, expect) in CASES.items():
        bundle = factory()
        report = build(bundle)
        text = render_zh(report)
        case_dir = out_dir / name
        case_dir.mkdir(parents=True, exist_ok=True)
        (case_dir / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        (case_dir / "report.md").write_text(text, encoding="utf-8")
        (case_dir / "bundle.json").write_text(
            json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
        sentences = "\n".join(report["conclusion"]["sentences"])
        haystack = sentences + "\n" + text
        checks = {}
        for token in expect["mustContain"]:
            checks[f"contains:{token}"] = token in haystack
        for token in expect["mustNotContain"]:
            checks[f"absent:{token}"] = token not in sentences
        checks["unconfirmed>="] = (len(report["conclusion"]["unconfirmed"])
                                   >= expect["expectUnconfirmedAtLeast"])
        if "expectModelConflicts" in expect:
            checks["modelConflicts=="] = (len(report["model"]["conflicts"])
                                          == expect["expectModelConflicts"])
        else:
            checks["conflicts=="] = (len(report["conclusion"]["conflicts"])
                                     == expect["expectConflicts"])
        # 所有替身都必须「零写入」：报告层不含任何写操作副作用
        checks["readOnly"] = report["source"].get("files") == bundle.get("files")
        passed = all(checks.values())
        all_passed = all_passed and passed
        results.append({"case": name, "passed": passed, "checks": checks,
                        "sentences": report["conclusion"]["sentences"],
                        "unconfirmed": len(report["conclusion"]["unconfirmed"]),
                        "conflicts": len(report["conclusion"]["conflicts"])})
    summary = {"schemaVersion": "08.1", "allPassed": all_passed,
               "caseCount": len(results), "passedCount": sum(r["passed"] for r in results),
               "results": results,
               "note": "替身只构造 JSON 证据并渲染报告，不触发任何写入、不连接编辑器、不调用模型"}
    (out_dir / "selftest.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary
