"""任务书05A 收尾：负例/正例退出码判定的针对性测试（纯离线，替身驱动）。

覆盖：
  - 正例：达成预期返回 0；缺语义证据/回滚未核验/ERC 有 error/身份冲突返回非 0。
  - 负例：必须预设提交 + 命中 insFFICIENT_VOLTAGE 类别与 C1 + 真实拒绝原因
    （器件库身份未变）+ 恢复 6.3V + 回滚核验；任何缺失返回非 0。
  - 其它类别的失败不得冒充负例成功；无语义目标也不得返回 0。
"""
import contextlib
import json
import importlib.util
import io
import sys
import unittest
from unittest.mock import MagicMock, patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
_spec = importlib.util.spec_from_file_location("demo05a", ROOT / "scripts" / "demo.py")
demo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(demo)

PULLUP_TARGET = {
    "targetId": "t-pull", "category": "missing_pullup", "status": "passed",
    "preconditionVerified": True, "postconditionVerified": True,
    "evidence": [
        {"check": "bridge_before", "net": "I2C_SCL", "otherNet": "3V3", "qualifyingBefore": None},
        {"check": "bridge_after", "net": "I2C_SCL", "otherNet": "3V3",
         "found": {"designator": "R91", "value": "4.7k", "componentName": "0603WAF4701T5E",
                   "nets": ["3V3", "I2C_SCL"], "identityConflicts": []}},
        {"check": "protected_loads", "count": 15, "violations": []},
    ],
    "unresolved": [],
}

NEGATIVE_TARGET = {
    "targetId": "t-neg", "category": "insufficient_voltage_derating", "status": "failed",
    "preconditionVerified": True, "postconditionVerified": False,
    "evidence": [{"check": "rating", "designator": "C1", "thresholdV": 7.5,
                  "before": {"voltageRating": 6.3, "manufacturerPart": ""},
                  "after": {"voltageRating": 25.0, "manufacturerPart": ""},
                  "evidenceTableHits": 0, "manufacturerRatingV": None, "supplierMismatch": False,
                  "note": "工程内可编辑字段(Voltage Rating/Description/型号字符串)不作为制造商证据"}],
    "unresolved": ["器件库身份未变（未实际换料）：仅修改工程字段不能证明耐压提升"],
}


def positive(**over):
    # 真实 result_fields 固定生成 checks 与 semanticTargets；替身须照此给出，
    # 否则即属「证据缺失」，按 05A 收尾要求不得计作成功。
    base = {"kind": "pullup", "status": "ROLLED_BACK", "semanticRepairVerified": True,
            "rollbackVerified": True, "erc": {"errorCount": 0, "warningCount": 23},
            "errors": [], "semanticTargets": [dict(PULLUP_TARGET)],
            "checks": dict(demo.VERIFY_CHECKS, barriersPassed=True)}
    base.update(over)
    return base


def negative(**over):
    base = {"kind": "negative", "status": "ROLLED_BACK", "semanticRepairVerified": False,
            "rollbackVerified": True, "erc": {"errorCount": 0, "warningCount": 20},
            "errors": [{"stage": "verify", "error": "复验未通过: " + json.dumps(demo.VERIFY_CHECKS)}],
            "semanticTargets": [dict(NEGATIVE_TARGET)],
            "ratingAfter": "6.3V", "setupStatus": "COMMITTED", "setupTransactionId": "setup-1",
            "setupErrors": [], "setupRatingBefore": "6.3V", "transactionId": "tx-1",
            "checks": dict(demo.VERIFY_CHECKS, barriersPassed=True)}
    base.update(over)
    return base


class RecordingReadinessTests(unittest.TestCase):
    def test_closed_session_history_only(self):
        cli = MagicMock()
        cli.run.return_value = {"ok": True, "value": [{"status": "closed"}, {"status": "opening"}, {}]}
        self.assertEqual(demo.active_sessions(cli), [{"status": "opening"}, {}])
        cli.run.return_value = {"ok": False, "value": []}
        with self.assertRaises(RuntimeError):
            demo.active_sessions(cli)


class PositiveExitCodeTests(unittest.TestCase):
    def test_expected_positive_passes(self):
        ok, problems = demo.evaluate_result("pullup", positive())
        self.assertTrue(ok, problems)

    def test_missing_semantic_evidence_fails(self):
        ok, problems = demo.evaluate_result("pullup", positive(semanticTargets=[]))
        self.assertFalse(ok)
        self.assertTrue(any("语义目标证据" in p for p in problems))

    def test_rollback_not_verified_fails(self):
        ok, problems = demo.evaluate_result("pullup", positive(rollbackVerified=False))
        self.assertFalse(ok)
        self.assertTrue(any("回滚核验" in p for p in problems))

    def test_erc_error_fails(self):
        ok, problems = demo.evaluate_result("pullup", positive(erc={"errorCount": 2}))
        self.assertFalse(ok)
        self.assertTrue(any("ERC" in p for p in problems))

    def test_identity_conflict_fails(self):
        target = dict(PULLUP_TARGET)
        target["evidence"] = list(PULLUP_TARGET["evidence"])
        target["evidence"][1] = dict(PULLUP_TARGET["evidence"][1])
        target["evidence"][1]["found"] = dict(PULLUP_TARGET["evidence"][1]["found"],
                                              identityConflicts=["实际料号 0603WAF5101T5E != 期望 0603WAF4701T5E"])
        ok, problems = demo.evaluate_result("pullup", positive(semanticTargets=[target]))
        self.assertFalse(ok)
        self.assertTrue(any("型号/规格冲突" in p for p in problems))

    def test_execution_error_fails(self):
        ok, problems = demo.evaluate_result("pullup", positive(errors=[{"stage": "verify", "error": "boom"}]))
        self.assertFalse(ok)
        self.assertTrue(any("执行错误" in p for p in problems))

    def test_non_rolled_back_fails(self):
        ok, problems = demo.evaluate_result("pullup", positive(status="MANUAL_REVIEW"))
        self.assertFalse(ok)
        self.assertTrue(any("ROLLED_BACK" in p for p in problems))


class NegativeExitCodeTests(unittest.TestCase):
    def test_expected_negative_passes(self):
        ok, problems = demo.evaluate_result("negative", negative())
        self.assertTrue(ok, problems)

    def test_missing_semantic_target_is_not_success(self):
        ok, problems = demo.evaluate_result("negative", negative(semanticTargets=[]))
        self.assertFalse(ok)
        self.assertTrue(any("语义目标数量" in p for p in problems))

    def test_wrong_category_is_not_success(self):
        other = dict(NEGATIVE_TARGET)
        other["category"] = "missing_pullup"
        ok, problems = demo.evaluate_result("negative", negative(semanticTargets=[other]))
        self.assertFalse(ok)
        self.assertTrue(any("拒绝类别不符" in p for p in problems))

    def test_other_rejection_reason_is_not_success(self):
        other = dict(NEGATIVE_TARGET)
        other["unresolved"] = ["修改后仍未找到合格通路"]
        ok, problems = demo.evaluate_result("negative", negative(semanticTargets=[other]))
        self.assertFalse(ok)
        self.assertTrue(any("拒绝原因未命中" in p for p in problems))

    def test_unrecovered_rating_is_not_success(self):
        ok, problems = demo.evaluate_result("negative", negative(ratingAfter="25V"))
        self.assertFalse(ok)
        self.assertTrue(any("未恢复原耐压" in p for p in problems))

    def test_setup_not_committed_is_not_success(self):
        ok, problems = demo.evaluate_result("negative", negative(setupStatus="REJECTED"))
        self.assertFalse(ok)
        self.assertTrue(any("预设未提交" in p for p in problems))

    def test_setup_rating_mismatch_is_not_success(self):
        ok, problems = demo.evaluate_result("negative", negative(setupRatingBefore="16V"))
        self.assertFalse(ok)
        self.assertTrue(any("预设未回读为 6.3V" in p for p in problems))

    def test_setup_error_is_not_success(self):
        ok, problems = demo.evaluate_result("negative", negative(setupErrors=["write failed"]))
        self.assertFalse(ok)
        self.assertTrue(any("预设步骤存在错误" in p for p in problems))

    def test_unrelated_pullup_target_is_not_success(self):
        other = dict(NEGATIVE_TARGET)
        other["category"] = "missing_pullup"
        other["evidence"] = [{"check": "rating", "designator": "C1", "thresholdV": 7.5,
                              "before": {"voltageRating": 6.3}, "after": {"voltageRating": 25.0}}]
        ok, problems = demo.evaluate_result("negative", negative(semanticTargets=[other]))
        self.assertFalse(ok)
        self.assertTrue(any("拒绝类别不符" in p for p in problems))

    def test_non_verify_error_is_not_success(self):
        ok, problems = demo.evaluate_result(
            "negative", negative(errors=[{"stage": "apply", "error": "write failed"}]))
        self.assertFalse(ok)
        self.assertTrue(any("非预期执行错误" in p for p in problems))

    def test_semantic_not_failed_is_not_success(self):
        ok, problems = demo.evaluate_result("negative", negative(semanticRepairVerified=True))
        self.assertFalse(ok)
        self.assertTrue(any("语义未判失败" in p for p in problems))

    def test_rollback_not_verified_is_not_success(self):
        ok, problems = demo.evaluate_result("negative", negative(rollbackVerified=False))
        self.assertFalse(ok)
        self.assertTrue(any("回滚核验" in p for p in problems))


class MainExitCodeTests(unittest.TestCase):
    """替身驱动 main：异常、错目标与真拒绝都必须给出正确退出码。"""

    def _run_main(self, argv, run_flow):
        fake_cli = MagicMock()
        fake_cli.open_project.return_value = MagicMock(session_id="s")
        # 真实 LcedaCli.close 返回 run() 解析后的 JSON 信封；替身须照此约定返回，
        # 否则「会话已确认关闭」无从成立（05A 收尾：关闭结果按真实接口判定）。
        fake_cli.close.return_value = {"ok": True, "value": {"sessionId": "s"}}
        with patch("lce_specguard.LcedaCli", return_value=fake_cli), \
                patch.object(demo, "run_flow", run_flow), \
                patch.object(sys, "argv", argv), \
                contextlib.redirect_stdout(io.StringIO()):
            return demo.main()

    def test_exception_returns_nonzero(self):
        def boom(*a, **k):
            raise RuntimeError("EDA 写入异常")
        self.assertEqual(1, self._run_main(["demo.py", "--real", "negative"], boom))

    def test_wrong_target_returns_nonzero(self):
        other = dict(NEGATIVE_TARGET)
        other["category"] = "missing_pullup"
        self.assertEqual(1, self._run_main(
            ["demo.py", "--real", "negative"],
            lambda *a, **k: negative(semanticTargets=[other])))

    def test_real_rejection_returns_zero(self):
        # 4.1.126 实测 55924297 准备、039a66b1 拒绝。仅保留退出码所需的回读。
        fixture = ROOT / "tests/fixtures/negative_c1_4.1.126.json"
        recorded = json.loads(fixture.read_text(encoding="utf8"))
        self.assertEqual(0, self._run_main(
            ["demo.py", "--real", "negative"],
            lambda *a, **k: recorded))

    def test_mixed_failures_return_nonzero(self):
        variants = [
            dict(erc={"errorCount": 1}), dict(erc=None), dict(erc={"errorCount": False}),
            dict(setupErrors=None), dict(errors=[]), dict(transactionId="setup-1"),
            dict(checks=dict(demo.VERIFY_CHECKS, barriersPassed=False)),
            dict(errors=[{"stage": "verify", "error": "复验未通过: timeout"}]),
            dict(errors=[{"stage": "verify", "error": "复验未通过: " +
                          json.dumps(dict(demo.VERIFY_CHECKS, netlistReadPassed=False))}]),
            dict(semanticTargets=[dict(NEGATIVE_TARGET, unresolved=NEGATIVE_TARGET["unresolved"] + ["timeout"])]),
            dict(semanticTargets=[dict(NEGATIVE_TARGET, evidence=NEGATIVE_TARGET["evidence"] * 2)]),
            dict(semanticTargets=[None]),
        ]
        for update in variants:
            with self.subTest(update=update):
                self.assertEqual(1, self._run_main(["demo.py", "--real", "negative"],
                                                  lambda *a, **k: negative(**update)))

    def test_wrong_positive_target_or_lost_load_returns_nonzero(self):
        for target in (dict(PULLUP_TARGET, category="missing_decoupling"),
                       dict(PULLUP_TARGET, evidence=PULLUP_TARGET["evidence"][:-1])):
            self.assertEqual(1, self._run_main(["demo.py", "--real", "pullup"],
                                              lambda *a, **k: positive(semanticTargets=[target])))

    def test_positive_unverified_rollback_returns_nonzero(self):
        self.assertEqual(1, self._run_main(
            ["demo.py", "--real", "pullup"],
            lambda *a, **k: positive(rollbackVerified=False)))

    def test_positive_expected_returns_zero(self):
        self.assertEqual(0, self._run_main(
            ["demo.py", "--real", "pullup"],
            lambda *a, **k: positive()))


if __name__ == "__main__":
    unittest.main()
