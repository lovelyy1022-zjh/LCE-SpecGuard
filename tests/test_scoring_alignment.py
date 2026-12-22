"""任务书 02 回归用例：结构化评分（类别/网络/定位三层）、NC 分类、数值判据。
离线运行，不连接模型或编辑器。"""
import copy
import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("benchmark_scoring_under_test", ROOT / "scripts" / "benchmark_models.py")
benchmark = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(benchmark)


def load(rel):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


CTX2 = load("tests/cases/case2_injected/context_snapshot.json")
CTX1 = load("tests/cases/case1_clean_mcu/context_snapshot.json")
CTX3 = load("tests/cases/case3_555_breathing/context_snapshot.json")
INFO2 = {"groundTruth": "tests/cases/case2_injected/ground_truth_defects.json"}
INFO3 = {"groundTruth": "tests/cases/case3_555_breathing/expected_review_points.json"}


def F(category, designator=None, pin=None, net=None, message=""):
    return {"category": category, "designator": designator, "pin": pin, "net": net, "message": message}


D1_OK = F("over_voltage_direct_drive", "U4", "2", "OV_5V_OUT", "U4.2 5V输出直连U2.14")


class Case2StructureTests(unittest.TestCase):
    def score(self, findings):
        return benchmark.score_case("case2_injected", {"findings": findings, "patches": []}, CTX2, INFO2)

    def test_01_right_category_wrong_net_no_hit(self):
        s = self.score([F("over_voltage_direct_drive", "U4", "2", "I2C_SDA", "电压域直连")])
        self.assertNotIn("D1_overvoltage_direct_drive", s["located"])
        self.assertEqual("0/4", s["detectionRate"])

    def test_02_right_category_net_wrong_pin_not_located(self):
        s = self.score([F("over_voltage_direct_drive", "U2", "99", "OV_5V_OUT", "PA4跨压")])
        self.assertNotIn("D1_overvoltage_direct_drive", s["located"])
        self.assertTrue(any(w["defectId"] == "D1_overvoltage_direct_drive" for w in s["wrongLocation"]))

    def test_03_equivalent_wording_and_network_level_equivalent_locator(self):
        s = self.score([
            F("overvoltage_direct_drive", "U2", "14", "OV_5V_OUT", "5V直连非耐压脚"),
            F("missing_decoupling", "U3", "8", "3V3", "3V3网无10nF~1uF去耦电容，影响U3"),
        ])
        self.assertIn("D1_overvoltage_direct_drive", s["located"])
        self.assertIn("D4_missing_decoupling", s["located"])

    def test_04_duplicate_reports_count_once(self):
        s = self.score([dict(D1_OK), dict(D1_OK), dict(D1_OK)])
        self.assertEqual(1, s["locatedCount"])
        self.assertEqual(2, s["duplicateCount"])
        self.assertEqual(2, s["duplicates"]["D1_overvoltage_direct_drive"])

    def test_05_legal_nc_reported_counts_as_nc_false_positive(self):
        s = self.score([F("unconnected_pins", "U2", "10", None, "PA0悬空需确认")])
        self.assertEqual(1, s["falsePositiveCount"])
        self.assertEqual(1, len(s["falsePositivesNC"]))
        self.assertEqual(0, s["pendingVerificationCount"])
        s1 = benchmark.score_case("case1_clean_mcu", {"findings": [F("unconnected_pins", "J1", "A6", None, "DP1悬空")]}, CTX1, {})
        self.assertFalse(s1["zeroFalsePositive"])

    def test_06_real_supply_dangling_not_filtered_by_nc(self):
        ctx = copy.deepcopy(CTX2)
        for comp in ctx["components"]:
            if comp["designator"] == "U2":
                for p in comp["pins"]:
                    if str(p["pinNumber"]) == "24":
                        p["net"] = None  # 模拟 VDD_1 真实悬空
        f = F("unconnected_pins", "U2", "24", None, "VDD_1电源脚悬空")
        self.assertEqual("required_pin", benchmark.classify_nc(f, ctx))
        s = benchmark.score_case("case2_injected", {"findings": [f], "patches": []}, ctx, INFO2)
        self.assertEqual(0, s["falsePositiveCount"])
        self.assertEqual(1, s["pendingVerificationCount"])

    def test_07_unannotated_extra_goes_to_pending_not_auto_fp(self):
        # 无可定位引脚、无法与上下文核对矛盾的额外报告：进待核实，不自动判误报
        s = self.score([F("other", None, None, None, "上拉电阻布局位置可疑但无手册依据")])
        self.assertEqual(0, s["falsePositiveCount"])
        self.assertEqual(1, s["pendingVerificationCount"])


class Case3NumericTests(unittest.TestCase):
    def test_08_wrong_calculation_cannot_hit_by_keywords(self):
        findings = [F("charge_current_review", "U4", "2", "PROG",
                      "PROG经R3=2k接地 充电电流 I=1200/R=12mA（错误结果） 振荡频率占空比555")]
        s = benchmark.score_case("case3_555_breathing", {"findings": findings}, CTX3, INFO3)
        by_id = {d["id"]: d for d in s["pointDetail"]}
        self.assertEqual("wrong_value", by_id["C3-05"]["status"])
        self.assertNotIn("C3-05", s["hit"])
        self.assertEqual("pending_human", by_id["C3-08"]["status"])
        self.assertNotIn("C3-08", s["hit"])

    def test_08b_correct_charge_current_hits(self):
        findings = [F("charge_current_review", "U4", "2", "PROG", "PROG经R3=2k接地，I=1200/R≈600mA")]
        s = benchmark.score_case("case3_555_breathing", {"findings": findings}, CTX3, INFO3)
        self.assertIn("C3-05", s["hit"])
        self.assertEqual("1/1", s["numericHitRate"])


class AcceptanceGateTests(unittest.TestCase):
    def _result(self):
        return {"provider": "vendor", "displayName": "V", "protocol": "openai", "version": "v", "status": "ok", "cases": {
            "case1_clean_mcu": {"score": {"zeroFalsePositive": True, "findingCount": 0, "pendingVerificationCount": 0}},
            "case2_injected": {"score": {"detectionRate": "4/4", "falsePositiveCount": 0, "pendingVerificationCount": 0},
                               "patch": {"applied": 3, "closedLoop": True, "ercErrorCount": 0, "rollbackConsistent": True}},
            "case3_555_breathing": {"score": {"scoringTrack": "llm_full_semantic", "pointHitRate": "5/5", "coreHitRate": "1/1", "falsePositives": [], "pendingHumanCount": 0}},
        }, "datasetValidation": {"validated": True, "revision": "r1"}}

    def test_09_missing_evidence_blocks_pass(self):
        r = self._result()
        r["cases"]["case2_injected"]["score"]["pendingVerificationCount"] = 1
        self.assertEqual("incomplete", benchmark.evaluate_acceptance(r)["state"])
        r2 = self._result()
        r2["cases"]["case3_555_breathing"]["score"]["pendingHumanCount"] = 1
        self.assertEqual("incomplete", benchmark.evaluate_acceptance(r2)["state"])

    def test_10_old_scores_without_new_evidence_fields_cannot_pass(self):
        r = self._result()
        for case in r["cases"].values():
            case["score"].pop("pendingVerificationCount", None)
            case["score"].pop("pendingHumanCount", None)
        self.assertNotEqual("passed", benchmark.evaluate_acceptance(r)["state"])


if __name__ == "__main__":
    unittest.main()
