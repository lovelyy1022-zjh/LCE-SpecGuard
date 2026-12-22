import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("context_audit", ROOT / "scripts/audit_benchmark_contexts.py")
audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit)


def component(designator, *pins):
    return {"designator": designator, "pins": [
        {"pinNumber": str(i + 1), "pinName": name, "net": net}
        for i, (name, net) in enumerate(pins)]}


class ContextAuditTests(unittest.TestCase):
    def test_stored_fixtures_pass_limited_preflight_after_rebuild(self):
        # 任务书 01：Case 1/2 已按严格引脚映射在新工程重建并回读，
        # 存储快照应通过有限规则预检（其通过不等于 datasetValidation.validated）。
        report = audit.audit_snapshots()
        self.assertTrue(report["passed"], report["cases"])
        self.assertFalse(report["datasetValidated"])
        for record in report["cases"]:
            with self.subTest(case=record["case"]):
                self.assertTrue(record["passed"], record["issues"])
                self.assertEqual([], record["issues"])

    def test_suffix_supply_and_ground_names_are_checked(self):
        result = audit.audit_context({"components": [
            component("U2", ("VDD_3", "GND"), ("VSS_2", None), ("VBAT", "I2C_SDA")),
        ]})
        self.assertEqual(2, sum(i["code"] == "supply_pin_on_wrong_net" for i in result["issues"]))
        self.assertTrue(any(i["code"] == "ground_pin_not_on_ground" for i in result["issues"]))

    def test_connected_fixture_passes_limited_preflight(self):
        result = audit.audit_context({"components": [
            component("J1", ("CC1", "CC1"), ("CC2", "CC2"), ("VBUS", "VBUS"), ("GND", "GND")),
            component("R1", ("1", "CC1"), ("2", "GND")),
            component("R2", ("1", "CC2"), ("2", "GND")),
            component("U2", ("VDD_1", "3V3"), ("VSS_1", "GND"), ("PA0", None)),
        ]})
        self.assertTrue(result["passed"], result["issues"])

    def test_empty_context_and_grounded_cc_do_not_pass(self):
        self.assertFalse(audit.audit_context({})["passed"])
        result = audit.audit_context({"components": [
            component("J1", ("CC1", "GND"), ("CC2", "GND")),
            component("R1", ("1", "GND"), ("2", "GND")),
            component("R2", ("1", "GND"), ("2", "GND")),
        ]})
        self.assertEqual(2, sum(i["code"] == "cc_pulldown_path_missing" for i in result["issues"]))

    def test_shorted_cc_and_absent_connector_supply_are_rejected(self):
        result = audit.audit_context({"components": [
            component("J1", ("CC1", "CC"), ("CC2", "CC")),
            component("R1", ("1", "CC"), ("2", "GND")),
            component("R2", ("1", "CC"), ("2", "GND")),
        ]})
        self.assertFalse(result["passed"])
        self.assertTrue(any(i["code"] == "cc_pins_shorted_together" for i in result["issues"]))
        self.assertEqual(2, sum(i["code"] == "missing_usb_supply_pin" for i in result["issues"]))


if __name__ == "__main__":
    unittest.main()
