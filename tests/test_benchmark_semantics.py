import importlib.util
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES_DIR = ROOT / "tests" / "cases"
sys.path.insert(0, str(CASES_DIR))

from pinmap import PinMapError, strict_pin  # noqa: E402
from semantic_assertions import (  # noqa: E402
    CASE1_EXPECTED,
    check_case1_contract,
    check_case2_contract,
)


def load(rel):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


class PinMapTests(unittest.TestCase):
    def setUp(self):
        self.placed = {"U2": {"pins": [
            {"pinNumber": "42", "pinName": "PB6"},
            {"pinNumber": "43", "pinName": "PB7"},
            {"pinNumber": "44", "pinName": "PB7"},
        ]}}

    def test_missing_pin_raises(self):
        with self.assertRaises(PinMapError):
            strict_pin(self.placed, "U2", "PB8")

    def test_number_name_mismatch_raises(self):
        with self.assertRaises(PinMapError):
            strict_pin(self.placed, "U2", "PB7", "42")

    def test_duplicate_name_without_number_raises(self):
        with self.assertRaises(PinMapError):
            strict_pin(self.placed, "U2", "PB7")

    def test_duplicate_name_disambiguated_by_number(self):
        self.assertEqual("44", strict_pin(self.placed, "U2", "PB7", "44")["pinNumber"])


class StoredSemanticsTests(unittest.TestCase):
    def test_case1_snapshot_matches_contract(self):
        ctx = load("tests/cases/case1_clean_mcu/context_snapshot.json")
        self.assertEqual([], check_case1_contract(ctx))
        self.assertEqual(0, ctx["erc"]["errorCount"])

    def test_case1_contract_file_matches_code_table(self):
        contract = load("tests/cases/case1_clean_mcu/clean_contract.json")
        file_rows = {(r["designator"], r["pinNumber"], r["pinName"]): r["net"]
                     for r in contract["expectedConnections"]}
        self.assertEqual(CASE1_EXPECTED, file_rows)
        self.assertEqual(0, contract["defectCount"])

    def test_case2_snapshot_and_four_injections(self):
        ctx = load("tests/cases/case2_injected/context_snapshot.json")
        gt = load("tests/cases/case2_injected/ground_truth_defects.json")
        self.assertEqual([], check_case2_contract(ctx, gt))
        self.assertEqual(4, gt["defectCount"])
        self.assertEqual(0, ctx["erc"]["errorCount"])

    def test_registry_points_at_same_projects_as_snapshots(self):
        reg = load("tests/cases/projects_registry.json")
        for case, rel in (("case1_clean_mcu", "tests/cases/case1_clean_mcu/context_snapshot.json"),
                          ("case2_injected", "tests/cases/case2_injected/context_snapshot.json")):
            with self.subTest(case=case):
                snap = load(rel)
                entry = reg["cases"][case]
                self.assertEqual(entry["projectName"].lstrip("/"),
                                 str(snap["project"]["name"]).lstrip("/"))
                self.assertEqual(entry["projectUuid"], snap["project"]["uuid"])
                self.assertEqual(entry["expected"]["componentCount"], snap["summary"]["componentCount"])
                self.assertEqual(entry["expected"]["netCount"], snap["summary"]["netCount"])
                self.assertEqual(sorted(entry["expected"]["nets"]),
                                 sorted(n["net"] for n in snap["nets"]))
        self.assertFalse(reg["cases"]["case1_clean_mcu"].get("datasetValidated", False))


if __name__ == "__main__":
    unittest.main()
