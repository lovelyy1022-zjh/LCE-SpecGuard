"""Offline circuit checks. Integration cases use only old field09 development copies."""
from pathlib import Path
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import loadspice as ls


def part(kind, a, b, value=""):
    return dict(kind=kind, pads={"1": (a, [a]), "2": (b, [b])}, sch=value, pcb=value)


def bus():
    return dict(devices=[["MAX30105", "", [["SDA", "D"], ["SCL", "K"],
                                             ["GND", "GND"], ["VDD", "1V8"]]]])


class LoadTests(unittest.TestCase):
    def test_unsupported(self):
        with patch.object(ls.sc, "_measure", side_effect=AssertionError):
            for p, vals in [(part("R", "D", "VIN"), [4700.]), (part("R", "D", "SDA_3V3"), [1.]),
                            (part("R", "D", "1V8"), [True]), (part("R", "D", "1V8"), [float("inf")])]:
                r = ls.evaluate(bus(), {}, "R1", p, "pullup", vals, Path("."))
                self.assertFalse(r["grounded"] or r["complete"] or r["allowed"])
                json.dumps(r, allow_nan=False)
            other = part("R", "D", "1V8", "4700")
            other["pcb"] = "330"
            r = ls.evaluate(bus(), {"R2": other}, "R1", part("R", "D", "1V8"), "pullup", [1e3], ".")
            self.assertFalse(r["grounded"])

    def test_pin_and_reference_exclusion(self):
        p = part("R", "D", "1V8", "99")
        c = ls._condition(bus(), {"R1": p}, "R1", p, "pullup")
        self.assertEqual(c["sameOhm"], [])
        self.assertEqual(c["pin"], "SDA")
        raw, rows = ls._deck(c, [100, 4700])
        self.assertEqual([r["violations"] for r in rows], [["sink_test"], []])
        self.assertNotIn(b"MAX30105", raw)
        self.assertNotIn(b"1V8", raw)

    def test_failure(self):
        for bad in (ValueError("private path"), {"sink_a0": .1, "rise_s0": .2}):
            with patch.object(ls.sc, "_measure", side_effect=[bad]):
                r = ls.evaluate(bus(), {}, "R1", part("R", "D", "1V8"), "pullup", [4700], ".")
                self.assertTrue(r["grounded"])
                self.assertFalse(r["complete"] or r["allowed"])
                self.assertNotIn("private path", json.dumps(r))

    def test_no_invented_load(self):
        p = part("C", "3.3V", "GND")
        self.assertIsNone(ls._condition({}, {}, "C1", p, "bulk"))
        c = ls._condition({}, {"R2": part("R", "3.3V", "GND", "10k")}, "C1", p, "bulk")
        self.assertFalse(c["constrained"])
        self.assertEqual(c["resistanceOhm"], 1e4)

    @unittest.skipUnless(os.getenv("RUN_LOAD_SPICE") == "1", "opt-in simulator")
    def test_simulator(self):
        root = HERE.parents[1] / "artifacts" / "operating-spice"
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as folder:
            for role, key, p, other in [
                    ("divider", "R1", part("R", "5V", "mid"), part("R", "mid", "GND", "1k")),
                    ("series", "R1", part("R", "in", "mid"), part("C", "mid", "GND", "22pF")),
                    ("filter", "C1", part("C", "mid", "GND"), part("R", "in", "mid", "1k")),
                    ("coupling", "C1", part("C", "in", "mid"), part("R", "mid", "GND", "22k")),
                    ("bulk", "C1", part("C", "5V", "GND"), part("R", "5V", "GND", "10k"))]:
                values = [10., 4700., 1e6] if key[0] == "R" else [22e-12, 1e-7, 1e-5]
                r = ls.evaluate({}, {"peer": other}, key, p, role, values, folder)
                self.assertTrue(r["complete"], (role, r))
                self.assertEqual(r["allowed"], values)
                self.assertEqual(r["batches"], 1)
                again = ls.evaluate({}, {"peer": other}, key, p, role, values, folder)
                self.assertEqual((again["cacheHits"], again["runs"]), (3, 0))

    @unittest.skipUnless(os.getenv("RUN_LOAD_OLD") == "1", "opt-in old field09 development copies")
    def test_old(self):
        sys.path.insert(0, str(HERE.parent / "field09"))
        import field_facts as ff
        root = HERE.parents[1] / "artifacts"
        for board, ref, role, xs, ok in [
            ("p05", "R9", "pullup", [100, 4700], [4700]),
            ("p05", "C3", "decoupling", [1e-7, 1e-6], [1e-7, 1e-6]),
            ("p10", "R1", "pulldown", [100, 5100, 10000], [5100])]:
            facts, parts, _ = ff.analyze(ff.read(root / "field09" / "sources" / board))
            p = parts.pop(ref)
            r = ls.evaluate(facts, parts, ref, p, role, xs, root / "operating-spice" / "old")
            self.assertTrue(r["complete"], r)
            self.assertEqual(r["allowed"], ok)


if __name__ == "__main__":
    unittest.main()
