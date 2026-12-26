"""Synthetic-only circuit regressions. Set RUN_INVERSE_SPICE=1 for real ngspice."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spicecheck as sc


class Tests(unittest.TestCase):
    def test_input(self):
        with patch.object(sc, "_backend", side_effect=AssertionError):
            for kind, values, role, a, b in [
                    ("R", [0], "pullup", 0, 1),
                    ("R", [True], "pullup", 0, 1),
                    ("R", [1e3], "pullup", 0, float("nan")),
                    ("R", [1e3], "pullup", 50, 49),
                    ("R", [float("inf")], "pullup", 0, 1),
                    ("C", [1e-6], "pullup", 0, 1),
                    ("R", ["100\n.end"], "pullup", 0, 1),
                    ("R", [100] * 13, "led", 0, 1)]:
                r = sc.evaluate(kind, values, role, a, b, Path("."))
                self.assertEqual((r["allowed"], r["runs"]), ([], 0))
                json.dumps(r, allow_nan=False)

    def test_parse(self):
        for bad in [b"x = NaN", b"x = 1\nx = 2", b"x = -1", b"x = 1\nfailed!", b""]:
            with self.assertRaises(ValueError):
                sc._parse(bad, ["x"])

    def test_failure_never_promotes_survivor(self):
        for bad in (OSError(), {"drive_a": .33}):
            with patch.object(sc, "_measure", side_effect=[{"drive_a": .0033}, bad]):
                r = sc.evaluate("R", [1000, 2000], "diagnostic", 0, 1e6, Path("."))
                self.assertFalse(r["complete"])
                self.assertFalse(r["allowed"])

    def test_inverse(self):
        for k, role, x, low in [("R", "pullup", 1000., 660), ("C", "bulk", 1e-5, 2e-6),
                                ("C", "decoupling", 1e-7, 2e-8), ("R", "series", 220., 33)]:
            _, tests = sc._experiment(k, role, x)
            self.assertAlmostEqual(sc._limits(k, tests)[0] / low, 1.)

    @unittest.skipUnless(os.environ.get("RUN_INVERSE_SPICE") == "1", "opt-in local ngspice")
    def test_real(self):
        folder = Path(__file__).resolve().parents[2] / "artifacts" / "inverse-spice"
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            root = Path(tmp)
            for kind, roles in sc.ROLES.items():
                for role in roles:
                    values = [1e3, 4700.] if kind == "R" else [1e-5, 2e-5]
                    r = sc.evaluate(kind, values, role, 0, 1e10, root)
                    self.assertTrue(r["complete"], r)
                    self.assertEqual(r["allowed"], values, r)
                    self.assertEqual(r["runs"] + r["cacheHits"], 2)
                    self.assertEqual(r["diagnosticOnly"], role == "diagnostic")
                    narrower = sc.evaluate(kind, values, role, 0, values[0], root)
                    self.assertEqual(narrower["allowed"], values[:1])
                    self.assertEqual(narrower["runs"], 0)
            r = sc.evaluate("R", [100, 4700, 4700, 1e6], "pullup", 0, 1e7, root)
            self.assertEqual(r["allowed"], [4700.], r)
            self.assertEqual(sc.evaluate("C", [1e-9, 1e-7, 1e-6], "decoupling",
                                         0, .5, root)["allowed"], [1e-7, 1e-6])


if __name__ == "__main__":
    unittest.main()
