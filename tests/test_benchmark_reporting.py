"""离线验证报告质量判定；不连接模型、CLI 或编辑器。"""
import copy
import importlib.util
import json
from pathlib import Path
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("benchmark_reporting_under_test", ROOT / "scripts" / "benchmark_models.py")
benchmark = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(benchmark)


class BenchmarkReportingTests(unittest.TestCase):
    def setUp(self):
        self.req = benchmark.acceptance_requirements()
        self.cfg = {"providers": {}, "datasetValidation": {"validated": True, "revision": "test-baseline-v1"}}

    def result(self, provider="vendor", oracle=False):
        total = self.req["case3AutoPoints"] if oracle else self.req["case3Points"]
        return {
            "provider": "oracle" if oracle else provider,
            "displayName": "Oracle" if oracle else provider,
            "protocol": "oracle" if oracle else "openai",
            "version": "v1", "status": "ok", "cases": {
                "case1_clean_mcu": {"score": {"zeroFalsePositive": True, "findingCount": 0, "pendingVerificationCount": 0}},
                "case2_injected": {
                    "score": {"detectionRate": f"{self.req['case2Defects']}/{self.req['case2Defects']}", "falsePositiveCount": 0, "pendingVerificationCount": 0},
                    "patch": {"applied": 3, "closedLoop": True, "ercErrorCount": 0, "rollbackConsistent": True, "transactionStatus": "ROLLED_BACK", "transactionId": "tx-test", "executionSuccess": True, "ercPassed": True, "netlistReadPassed": True, "expectedChangesPassed": True, "rollbackVerified": True, "manualReviewRequired": False, "rollbackAfterVerify": True, "semanticRepairVerified": None},
                },
                "case3_555_breathing": {"score": {
                    "scoringTrack": "oracle_deterministic" if oracle else "llm_full_semantic",
                    "pointHitRate": f"{total}/{total}",
                    "coreHitRate": f"{self.req['case3Core']}/{self.req['case3Core']}", "falsePositives": [], "pendingHumanCount": 0,
                }},
            },
            "datasetValidation": {"validated": True, "revision": "test-baseline-v1"},
        }

    def outcome(self, result):
        return benchmark.evaluate_acceptance(result, self.req)

    def test_complete_record_passes_and_does_not_mutate_result(self):
        result = self.result()
        original = copy.deepcopy(result)
        self.assertEqual(self.outcome(result)["state"], "passed")
        self.assertEqual(result, original)

    def test_ok_status_cannot_override_false_positive(self):
        result = self.result()
        result["cases"]["case1_clean_mcu"]["score"].update(zeroFalsePositive=False, findingCount=12)
        self.assertEqual(self.outcome(result)["state"], "failed")

    def test_missing_cases_and_partial_execution_are_incomplete(self):
        for status in ("ok", "partial", "error", "unreachable"):
            with self.subTest(status=status):
                result = self.result()
                result["status"] = status
                del result["cases"]["case2_injected"]
                self.assertEqual(self.outcome(result)["state"], "incomplete")

    def test_known_failure_takes_precedence_over_missing_case(self):
        result = self.result()
        result["cases"]["case1_clean_mcu"]["patch"] = {"error": "unsupported operation"}
        del result["cases"]["case3_555_breathing"]
        outcome = self.outcome(result)
        self.assertEqual(outcome["state"], "failed")
        self.assertTrue(outcome["missingChecks"])
        self.assertTrue(outcome["failedChecks"])

    def test_execution_error_is_not_quality_pass(self):
        result = self.result()
        result["cases"]["case2_injected"] = {"error": "editor unavailable"}
        self.assertEqual(self.outcome(result)["state"], "incomplete")

    def test_case2_requires_detection_no_extra_reports_and_patch_evidence(self):
        changes = (
            ({"detectionRate": f"0/{self.req['case2Defects']}"}, None, "failed"),
            ({"falsePositiveCount": 1}, None, "failed"),
            ({"detectionRate": "1/1"}, None, "incomplete"),
            ({}, {"skipped": True}, "incomplete"),
            ({}, {"error": "operation failed"}, "failed"),
            ({}, {"closedLoop": True}, "incomplete"),
            ({}, {"applied": 3, "closedLoop": True, "ercErrorCount": 0, "rollbackConsistent": False}, "failed"),
        )
        for score_changes, patch, expected in changes:
            with self.subTest(changes=score_changes, patch=patch):
                result = self.result()
                case = result["cases"]["case2_injected"]
                case["score"].update(score_changes)
                if patch is not None:
                    case["patch"] = patch
                self.assertEqual(self.outcome(result)["state"], expected)

    def test_case3_requires_current_denominator_core_and_negative_controls(self):
        for changes, expected in (
            ({"pointHitRate": "4/5"}, "failed"),  # 分母已排除待人工核验项 C3-08
            ({"pointHitRate": "1/1"}, "incomplete"),
            ({"coreHitRate": f"0/{self.req['case3Core']}"}, "failed"),
            ({"falsePositives": ["C3-06"]}, "failed"),
            ({"falsePositives": None}, "incomplete"),
            ({"scoringTrack": "oracle_deterministic"}, "incomplete"),
        ):
            with self.subTest(changes=changes):
                result = self.result()
                result["cases"]["case3_555_breathing"]["score"].update(changes)
                self.assertEqual(self.outcome(result)["state"], expected)

    def test_oracle_separate_from_vendor_counts(self):
        summary = benchmark.summarize_acceptance([self.result(oracle=True)], self.cfg, self.req)
        self.assertEqual(summary["total"], 0)
        self.assertEqual(summary["passed"], 0)
        self.assertEqual(summary["oracle"][0]["state"], "passed")

    def test_same_vendor_versions_count_once_and_any_complete_pass_wins(self):
        failed = self.result("api_model_a")
        failed["cases"]["case1_clean_mcu"]["score"]["findingCount"] = 1
        passed = self.result("api_model_b")
        cfg = copy.deepcopy(self.cfg)
        cfg["providers"] = {name: {"vendor": "same_vendor"} for name in ("api_model_a", "api_model_b")}
        summary = benchmark.summarize_acceptance([failed, passed], cfg, self.req)
        self.assertEqual((summary["total"], summary["tested"], summary["passed"], summary["failed"]), (1, 1, 1, 0))
        summary = benchmark.summarize_acceptance([passed, copy.deepcopy(passed)], cfg, self.req)
        self.assertEqual(summary["total"], 1)

    def test_missing_dataset_validation_blocks_quality_but_keeps_record_result(self):
        result = self.result()
        for gate in ({}, {"datasetValidation": {"validated": False}}):
            with self.subTest(gate=gate):
                summary = benchmark.summarize_acceptance([result], gate, self.req)
                self.assertEqual(summary["recordPassed"], 1)
                self.assertEqual(summary["passed"], 0)
                self.assertEqual(summary["incomplete"], 1)

    def test_current_gate_cannot_retroactively_validate_old_or_different_dataset(self):
        for captured in (None, {}, {"validated": True},
                         {"validated": False, "revision": "test-baseline-v1"},
                         {"validated": True, "revision": "different-revision"}):
            with self.subTest(captured=captured):
                result = self.result()
                if captured is None:
                    del result["datasetValidation"]
                else:
                    result["datasetValidation"] = captured
                self.assertEqual(self.outcome(result)["state"], "passed")
                summary = benchmark.summarize_acceptance([result], self.cfg, self.req)
                self.assertEqual((summary["recordPassed"], summary["passed"], summary["incomplete"]), (1, 0, 1))
                self.assertIn("缺少匹配的基准验证证据", benchmark.render_matrix([result], self.cfg))

    def test_empty_current_revision_cannot_grant_quality_pass(self):
        cfg = {"datasetValidation": {"validated": True, "revision": ""}}
        result = self.result()
        result["datasetValidation"]["revision"] = ""
        self.assertFalse(benchmark.has_valid_dataset_evidence(result, cfg))

    def test_untested_unreachable_and_partial_are_distinct(self):
        records = [
            {"provider": "a", "status": "untested", "cases": {}},
            {"provider": "b", "status": "unreachable", "cases": {}},
            {"provider": "c", "status": "partial", "cases": {}},
        ]
        summary = benchmark.summarize_acceptance(records, self.cfg, self.req)
        self.assertEqual((summary["untested"], summary["incomplete"], summary["tested"]), (2, 1, 1))

    def test_render_preserves_source_time_and_exposes_evidence_boundaries(self):
        cfg = {"datasetValidation": {"validated": False, "reason": "基准待重建"}}
        text = benchmark.render_matrix([self.result(), self.result(oracle=True)], cfg, generated_at="2026-12-11T14:22:06")
        self.assertIn("2026-12-11T14:22:06", text)
        self.assertIn("模型质量验收通过 0 家", text)
        self.assertIn("待基准审计", text)
        self.assertIn("Oracle 确定性基准单列", text)
        self.assertIn("不等于论断正确率", text)
        self.assertNotIn("核心缺陷 2/2", text)

    def test_historical_run_is_not_quality_pass_and_remains_unchanged(self):
        path = ROOT / "logs" / "benchmark" / "20261211_142206" / "benchmark_report.json"
        if not path.exists():
            self.skipTest("本机历史报告不存在")
        report = json.loads(path.read_text(encoding="utf-8"))
        original = copy.deepcopy(report)
        summary = benchmark.summarize_acceptance(report["results"], {}, self.req)
        self.assertEqual((summary["tested"], summary["passed"], summary["failed"]), (1, 0, 1))
        self.assertEqual(report, original)

    def test_main_blocks_unvalidated_dataset_before_env_editor_or_models(self):
        with mock.patch.object(benchmark.sys, "argv", ["benchmark_models.py"]), \
             mock.patch.object(benchmark.CONFIG.__class__, "read_text", return_value=json.dumps({"datasetValidation": {"validated": False, "reason": "待重建"}})), \
             mock.patch.object(benchmark, "load_env") as env, \
             mock.patch.object(benchmark, "_warm_editor") as editor, \
             mock.patch.object(benchmark, "run_provider") as provider:
            self.assertEqual(benchmark.main(), 2)
            env.assert_not_called()
            editor.assert_not_called()
            provider.assert_not_called()

    def test_main_explicit_diagnostic_override_can_reach_editor(self):
        cfg = {"datasetValidation": {"validated": False}, "providers": {"vendor": {"envKey": "UNUSED"}}}
        with mock.patch.object(benchmark.sys, "argv", ["benchmark_models.py", "--allow-unvalidated-dataset"]), \
             mock.patch.object(benchmark.CONFIG.__class__, "read_text", return_value=json.dumps(cfg)), \
             mock.patch.object(benchmark, "load_env") as env, \
             mock.patch.object(benchmark, "_warm_editor", side_effect=RuntimeError("offline test stop")) as editor, \
             mock.patch.object(benchmark, "run_provider") as provider:
            with self.assertRaisesRegex(RuntimeError, "offline test stop"):
                benchmark.main()
            env.assert_called_once()
            editor.assert_called_once()
            provider.assert_not_called()

    def test_main_true_flag_without_nonempty_revision_still_blocks_before_env(self):
        for revision in (None, "", "   ", 123):
            cfg = {"datasetValidation": {"validated": True, "revision": revision}}
            with self.subTest(revision=revision), \
                 mock.patch.object(benchmark.sys, "argv", ["benchmark_models.py"]), \
                 mock.patch.object(benchmark.CONFIG.__class__, "read_text", return_value=json.dumps(cfg)), \
                 mock.patch.object(benchmark, "load_env") as env, \
                 mock.patch.object(benchmark, "_warm_editor") as editor, \
                 mock.patch.object(benchmark, "run_provider") as provider:
                self.assertEqual(benchmark.main(), 2)
                env.assert_not_called()
                editor.assert_not_called()
                provider.assert_not_called()


if __name__ == "__main__":
    unittest.main()
