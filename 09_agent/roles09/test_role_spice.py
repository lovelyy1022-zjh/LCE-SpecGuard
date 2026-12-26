"""No network, no blind samples. Enable local executable tests with RUN_ROLE_SPICE=1."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import role_spice as rs


def passive(k, a, b, q=""):
    return dict(kind=k, sch=q, pcb=q, pads={"1": (a, [a]), "2": (b, [b])})


def ldo(name):
    return dict(devices=[["VREG_SOT23-5", name, [("IN", "VIN"), ("OUT", "3V3"), ("GND", "GND")]]])


def bus():
    return dict(devices=[
        ["BSS138", "", [("S", "SDA_LOW"), ("D", "SDA_HIGH"), ("G", "3V3")]],
        ["sensor", "", [("SDA", "SDA_LOW"), ("SCL", "SCL_LOW"), ("GND", "GND"), ("VDD", "3V3")]]])


class RoleTests(unittest.TestCase):
    def test_regulator_roles(self):
        p = passive("C", "VIN", "GND")
        r = rs.identify(ldo("AP2127K-3.3"), {}, "C1", p)
        self.assertEqual((r["role"], r["preferredSI"]), ("regulator_input", 1e-6))
        r = rs.identify(ldo("AP7312-1833"), {}, "C1", p)
        self.assertNotIn("preferredSI", r)
        output = passive("C", "3V3", "GND")
        r = rs.identify(ldo("MCP1700"), {}, "C1", output)
        self.assertEqual(r["role"], "regulator_output")
        self.assertNotIn("preferredSI", r)

    def test_parallel_bank(self):
        p = passive("C", "3V3", "GND", "47uF")
        other = passive("C", "GND", "3V3", "100nF")
        r, c = rs._resolve(ldo("MIC5225-3.3"), {"C2": other, "C1": p}, "C1", p)
        self.assertNotIn("preferredSI", r)
        self.assertAlmostEqual(c["parallelF"] / 1e-7, 1)
        other["pcb"] = "1uF"
        self.assertIsNone(rs._resolve(ldo("MIC5225-3.3"), {"C2": other}, "C1", p)[1])

    def test_interfaces(self):
        p = passive("R", "SDA_LOW", "3V3")
        role, c = rs._resolve(bus(), {"R1": passive("R", "5V", "SDA_HIGH", "10k")}, "R2", p)
        self.assertEqual((role["role"], c["mode"]), ("i2c_pullup", "translated_sda"))
        rails = passive("R", "1.8V", "3V3")
        self.assertEqual(rs.identify({}, {}, "R1", rails)["role"], "cross_rail")
        self.assertNotIn("preferredSI", rs.identify({}, {}, "R1", rails))
        for n, expected in [("VCAP", "bulk"), ("XTAL1", "timing")]:
            r = rs.identify(dict(devices=[["part", "", [(n, "N")]]]), {}, "C1", passive("C", "N", "GND"))
            self.assertEqual(r["role"], expected)

    def test_invalid(self):
        bad = passive("C", "VIN", "GND")
        bad["ambiguous"] = True
        r = rs.evaluate(ldo("AP7312"), {}, "C1", bad, "diagnostic", [1e-7], ".")
        self.assertFalse(r["grounded"] or r["complete"] or r["allowed"])
        r = rs.evaluate({}, {}, "R1", passive("R", "1V8", "3V3"), "diagnostic", [True], ".")
        self.assertFalse(r["complete"])
        json.dumps(r, allow_nan=False)

    @unittest.skipUnless(os.getenv("RUN_ROLE_SPICE") == "1", "opt-in ngspice regression")
    def test_simulations(self):
        with tempfile.TemporaryDirectory() as root:
            for facts, parts, ref, part, vals, expected in (
               (ldo("MIC5225-3.3"), {}, "C1", passive("C", "3V3", "GND"), [1e-7, 1e-6], [1e-6]),
               (bus(), {"R2": passive("R", "5V", "SDA_HIGH", "10k")}, "R1",
                passive("R", "SDA_LOW", "3V3"), [1000, 4700], [4700]),
               ({}, {}, "R1", passive("R", "3V3", "1V8"), [100, 4700], [100, 4700])):
                r = rs.evaluate(facts, parts, ref, part, "diagnostic", vals, root)
                self.assertTrue(r["complete"], r)
                self.assertEqual(r["allowed"], expected)
                second = rs.evaluate(facts, parts, ref, part, "diagnostic", vals, root)
                self.assertEqual(second["cacheHits"], len(vals))

    @unittest.skipUnless(os.getenv("RUN_ROLE_OLD") == "1", "old boards only")
    def test_old(self):
        sys.path.insert(0, str(HERE.parent / "field09"))
        import field_facts as ff
        with tempfile.TemporaryDirectory() as temp:
            for suite, board, ref, role in (("field09", "p10", "R3", "series"),
                    ("operating09", "p03", "R4", "i2c_pullup"),
                    ("operating09", "p03", "C1", "regulator_output")):
                folder = HERE.parents[1] / "artifacts" / suite / "sources" / board
                facts, parts, _ = ff.analyze(ff.read(folder))
                p = parts.pop(ref)
                self.assertEqual(rs.identify(facts, parts, ref, p)["role"], role)
                values = [27., 100., 4700.] if ref[0] == "R" else [1e-7, 1e-6]
                answer = rs.evaluate(facts, parts, ref, p, role, values, temp)
                self.assertTrue(answer["complete"], answer)


if __name__ == "__main__":
    unittest.main()
