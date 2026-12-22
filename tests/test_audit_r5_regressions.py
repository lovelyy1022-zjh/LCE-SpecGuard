# -*- coding: utf-8 -*-
"""任务书 06 R5 整改回归测试：写前动态复查活动会话。

锁定 R5 唯一剩余项：cmd_copy 原先只在启动/关闭阶段盘点，
建图与模型推理期间用户新开编辑器不会被发现。
全部离线/替身：不连模型、不开真实编辑器、不使用真实他人会话。
"""
from __future__ import annotations

import argparse
import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

WS = Path(__file__).resolve().parent.parent
for p in (WS / "src", WS / "tests", WS / "scripts", WS / "tests" / "cases"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from lce_specguard.agent_loop import (LiveSource, session_audit_problems,
                                      verify_live_identity)

FROZEN = WS / "09_agent" / "frozen"

IDENT = {"projectId": "mine-project", "pageUuid": "mine-page",
         "schematicName": "S", "pageName": "P", "sessionId": "mine"}


def frozen(case: str) -> dict:
    return json.loads((FROZEN / case / "input.json").read_text(encoding="utf-8"))


def good_tx() -> dict:
    return {
        "transactionId": "t", "status": "ROLLED_BACK", "applied": 1,
        "execution": {"success": True, "appliedCount": 1},
        "verification": {"ercPassed": True, "netlistReadPassed": True,
                         "expectedChangesPassed": True,
                         "semanticRepairVerified": True, "passed": True,
                         "erc": {"errorCount": 0},
                         "semanticVerification": {"targets": [
                             {"targetId": "missing_pullup:I2C_SCL", "status": "passed",
                              "preconditionVerified": True,
                              "postconditionVerified": True}]}},
        "rollback": {"verified": True, "consistent": True, "differences": []},
        "manualReviewRequired": False,
    }


# ============================================================ 单元：盘点结果判定

class TestR5SessionAuditUnit:
    def test_ok_when_own_active_and_no_foreign(self):
        audit = {"ok": True, "total": 1,
                 "active": [{"sessionId": "mine", "status": "active"}],
                 "foreign": [], "conflicts": []}
        res = session_audit_problems(audit, dict(IDENT))
        assert res["ok"] is True
        assert res["stage"] is None
        assert res["problems"] == []

    def test_foreign_active_blocks(self):
        audit = {"ok": True, "total": 2,
                 "active": [{"sessionId": "mine", "status": "active"},
                            {"sessionId": "foreign", "status": "active"}],
                 "foreign": [{"sessionId": "foreign", "status": "active"}]}
        res = session_audit_problems(audit, dict(IDENT))
        assert res["ok"] is False
        assert res["stage"] == "session_conflict"
        assert any("外部活动会话" in p for p in res["problems"])

    def test_audit_failure_blocks(self):
        res = session_audit_problems({"ok": False, "error": "audit down"},
                                     dict(IDENT))
        assert res["ok"] is False
        assert res["stage"] == "session_audit_failed"

    def test_own_session_missing_blocks(self):
        """自有会话已不在活动列表（被关闭/替换）也必须阻断。"""
        audit = {"ok": True, "total": 0, "active": [], "foreign": []}
        res = session_audit_problems(audit, dict(IDENT))
        assert res["ok"] is False
        assert res["stage"] == "session_not_active"

    def test_none_audit_blocks(self):
        res = session_audit_problems(None, dict(IDENT))
        assert res["ok"] is False
        assert res["stage"] == "session_audit_failed"

    def test_missing_expected_session_blocks(self):
        audit = {"ok": True, "total": 1,
                 "active": [{"sessionId": "mine", "status": "active"}],
                 "foreign": []}
        res = session_audit_problems(audit, {"projectId": "x"})
        assert res["ok"] is False
        assert res["stage"] == "session_not_active"


class TestR5VerifyLiveIdentityUsesAudit:
    def _probe(self, audit):
        p = MagicMock()
        p.session_id = lambda: "mine"
        p.current_project_uuid = lambda: "mine-project"
        p.session_audit = lambda: audit
        return p

    def test_conflict_makes_identity_fail(self):
        audit = {"ok": True, "total": 2,
                 "active": [{"sessionId": "mine", "status": "active"},
                            {"sessionId": "foreign", "status": "active"}],
                 "foreign": [{"sessionId": "foreign", "status": "active"}]}
        res = verify_live_identity(self._probe(audit), dict(IDENT),
                                   {"meta": dict(IDENT)})
        assert res["ok"] is False
        assert res["stage"] == "session_conflict"

    def test_clean_audit_passes(self):
        audit = {"ok": True, "total": 1,
                 "active": [{"sessionId": "mine", "status": "active"}],
                 "foreign": []}
        res = verify_live_identity(self._probe(audit), dict(IDENT),
                                   {"meta": dict(IDENT)})
        assert res["ok"] is True
        assert res["stage"] is None

    def test_missing_callback_blocks(self):
        """未提供盘点回调 = 无法确认冲突，必须阻断。"""
        p = MagicMock(spec=["session_id", "current_project_uuid"])
        p.session_id = lambda: "mine"
        p.current_project_uuid = lambda: "mine-project"
        res = verify_live_identity(p, dict(IDENT), {"meta": dict(IDENT)})
        assert res["ok"] is False


# ============================================================ 命令入口：四种会话场景

class TestR5CommandSessionScenarios:
    """复刻 verify_current.py 末尾四个场景，验收表要求逐项对齐。"""

    def _run(self, tmp_path, mode: str):
        import agent_review as ar
        import builder
        snap = frozen("case2_injected")
        tmp_path.mkdir(parents=True, exist_ok=True)
        with patch("lce_specguard.LcedaCli") as C, \
             patch.object(ar, "OllamaClient") as client, \
             patch.object(builder, "CaseBuilder") as B, \
             patch.object(ar, "_inject_single_defect", return_value={}) as inject, \
             patch.object(ar, "_fixed_plan",
                          return_value=([{"tool": "finalize", "args": {"findings": []}}]
                                        if mode == "normal_no_action"
                                        else ar._fixed_plan("missing_pullup"))), \
             redirect_stdout(io.StringIO()):
            api = C.return_value
            api.open_blank.return_value = SimpleNamespace(session_id="mine")
            api.run.return_value = {}
            client.return_value.verify_identity.return_value = {}
            client.return_value.summary.return_value = {}
            bb = B.return_value
            ident = dict(IDENT)
            bb.project_uuid = bb.create_project.return_value = ident["projectId"]
            bb.board = bb.create_board.return_value = {
                "partCount": 0,
                "schematic": {"name": ident["schematicName"],
                              "pages": [{"name": ident["pageName"],
                                         "uuid": ident["pageUuid"]}]}}
            bb.verify.return_value = {"erc": {}}
            tk = bb.attach.return_value
            tk.extract_electrical_context.return_value = dict(snap, meta=dict(ident))
            tk.apply_schematic_patch.return_value = good_tx()
            tk.project_id, tk.page_uuid = ident["projectId"], ident["pageUuid"]
            tk.schematic_name, tk.page_name = ident["schematicName"], ident["pageName"]
            bb.session_id = "mine"
            tk.session = "mine"
            tk.session_id = lambda: tk.session
            tk.current_project_uuid = lambda: ident["projectId"]

            def foreign_active():
                return (mode == "foreign_before_start"
                        or (mode == "foreign_before_inject" and bb.create_board.called)
                        or (mode == "new_foreign_before_patch" and inject.called)
                        or (mode == "transient_before_patch"
                            and inject.called and not api.run.called))

            def sessions():
                if mode == "audit_fails_before_patch" and inject.called:
                    raise RuntimeError("audit down")
                rows = []
                if api.open_blank.called:
                    rows.append({"sessionId": "mine",
                                 "status": "closed" if api.run.called else "active"})
                if foreign_active():
                    rows.append({"sessionId": "foreign", "status": "active"})
                return rows

            api.list_sessions.side_effect = sessions
            args = argparse.Namespace(out=str(tmp_path), defect="missing_pullup",
                                      base_url="http://127.0.0.1", model="local",
                                      timeout=1, plan="fixed", max_rounds=5,
                                      case_timeout=5, instruction="x")
            rc = ar.cmd_copy(args)
            doc = json.loads(next(Path(tmp_path).glob("*/copy_report.json")).read_text(
                encoding="utf-8"))
        return inject, tk, rc, doc

    def test_foreign_before_start_still_blocks(self, tmp_path):
        """启动时已存在外部会话：保持 0 / 0 / 3。"""
        inject, tk, rc, doc = self._run(tmp_path / "fbs", "foreign_before_start")
        assert inject.call_count == 0
        assert tk.apply_schematic_patch.call_count == 0
        assert rc == 3
        assert doc["finalStateOk"] is False

    def test_foreign_before_inject_zero_inject(self, tmp_path):
        """建板后出现外部会话：验收要求 0 / 0 / 非零。"""
        inject, tk, rc, doc = self._run(tmp_path / "fbi", "foreign_before_inject")
        assert inject.call_count == 0
        assert tk.apply_schematic_patch.call_count == 0
        assert rc != 0
        assert doc["finalStateOk"] is False
        assert doc["transactionConclusion"]["conclusion"] == "blocked_session_conflict"

    def test_new_foreign_before_patch_zero_write(self, tmp_path):
        """注入后出现外部会话：验收要求 1 / 0 / 非零。"""
        inject, tk, rc, doc = self._run(tmp_path / "nfbp", "new_foreign_before_patch")
        assert inject.call_count == 1
        assert tk.apply_schematic_patch.call_count == 0
        assert rc != 0
        assert doc["finalStateOk"] is False
        assert doc["transactionConclusion"]["conclusion"] == \
            "blocked_session_conflict_before_patch"

    def test_transient_before_patch_zero_write_nonzero_exit(self, tmp_path):
        """写前存在、清理时已消失：验收要求 1 / 0 / 非零（关闭后冲突消失也不清除阻断）。"""
        inject, tk, rc, doc = self._run(tmp_path / "tbp", "transient_before_patch")
        assert inject.call_count == 1
        assert tk.apply_schematic_patch.call_count == 0
        assert rc != 0
        assert doc["finalStateOk"] is False
        assert doc["transactionConclusion"]["conclusion"] == \
            "blocked_session_conflict_before_patch"

    def test_audit_failure_before_patch_blocks(self, tmp_path):
        inject, tk, rc, doc = self._run(tmp_path / "afbp", "audit_fails_before_patch")
        assert inject.call_count == 1
        assert tk.apply_schematic_patch.call_count == 0
        assert rc != 0
        assert doc["finalStateOk"] is False
        assert doc["transactionConclusion"]["conclusion"] == \
            "blocked_session_audit_failed_before_patch"

    def test_clean_path_still_succeeds(self, tmp_path):
        """无冲突时共用路径必须可用（保留正例）。"""
        inject, tk, rc, doc = self._run(tmp_path / "ok", "valid")
        assert inject.call_count == 1
        assert tk.apply_schematic_patch.call_count == 1
        assert rc == 0
        assert doc["finalStateOk"] is True
        assert doc["transactionConclusion"]["conclusion"] == "success"

    def test_normal_no_action_unchanged(self, tmp_path):
        inject, tk, rc, doc = self._run(tmp_path / "nna", "normal_no_action")
        assert tk.apply_schematic_patch.call_count == 0
        assert rc == 0
        assert doc["finalStateOk"] is True
        assert doc["transactionConclusion"]["conclusion"] == "no_action"

    def test_audit_recorded_in_report(self, tmp_path):
        """报告要记录检查阶段、结果和原因。"""
        inject, tk, rc, doc = self._run(tmp_path / "rec", "new_foreign_before_patch")
        ev = (doc["cases"]["missing_pullup"]["execution"].get("identityEvidence") or {})
        assert ev.get("sessionAuditStage") == "session_conflict"
        assert "foreign" in (ev.get("sessionAudit") or {}).get("foreignSessionIds", [])
        assert doc["transactionConclusion"]["blockedReason"] == \
            "session_conflict_before_patch"
        assert doc["transactionConclusion"]["reason"]


class TestR5LiveSourceAuditCallback:
    def test_execute_plan_calls_audit_each_time(self):
        """LiveSource 每次补丁前都重新盘点（不是复用启动结果）。"""
        snap = frozen("case2_injected")
        calls = {"n": 0}

        def audit():
            calls["n"] += 1
            return {"ok": True, "total": 1,
                    "active": [{"sessionId": "mine", "status": "active"}],
                    "foreign": []}

        tk = MagicMock()
        tk.extract_electrical_context.return_value = dict(snap, meta=dict(IDENT))
        tk.apply_schematic_patch.return_value = good_tx()
        tk.session_id = lambda: "mine"
        tk.current_project_uuid = lambda: "mine-project"
        src = LiveSource(tk, allow_write=True, expected_identity=dict(IDENT),
                         session_audit=audit)
        from lce_specguard.evidence_gate import ContextView, gate_plan
        prop = {"op": "add_pullup", "at": "U2.42", "net": "I2C_SCL",
                "to": "3V3", "value": "4.7k", "findingId": "F1",
                "evidence": "I2C_SCL 成员 U2.42/U3.4 无上拉电阻"}
        plan = gate_plan([prop], ContextView(snap), allow_write=True, strict=True)
        rep = src.execute_plan(plan)
        assert calls["n"] >= 1
        assert rep["executed"] is True

    def test_execute_plan_blocks_on_conflict(self):
        snap = frozen("case2_injected")
        tk = MagicMock()
        tk.extract_electrical_context.return_value = dict(snap, meta=dict(IDENT))
        tk.apply_schematic_patch.return_value = good_tx()
        tk.session_id = lambda: "mine"
        tk.current_project_uuid = lambda: "mine-project"
        src = LiveSource(tk, allow_write=True, expected_identity=dict(IDENT),
                         session_audit=lambda: {
                             "ok": True, "total": 2,
                             "active": [{"sessionId": "mine", "status": "active"},
                                        {"sessionId": "foreign", "status": "active"}],
                             "foreign": [{"sessionId": "foreign", "status": "active"}]})
        from lce_specguard.evidence_gate import ContextView, gate_plan
        prop = {"op": "add_pullup", "at": "U2.42", "net": "I2C_SCL",
                "to": "3V3", "value": "4.7k", "findingId": "F1",
                "evidence": "I2C_SCL 成员 U2.42/U3.4 无上拉电阻"}
        plan = gate_plan([prop], ContextView(snap), allow_write=True, strict=True)
        rep = src.execute_plan(plan)
        assert tk.apply_schematic_patch.call_count == 0
        assert rep["ok"] is False
        assert rep["blockedReason"] == "session_conflict_before_patch"
