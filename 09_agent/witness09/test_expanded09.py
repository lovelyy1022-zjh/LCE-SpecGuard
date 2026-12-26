import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import expanded as ex


def sensor(**changes):
    pins = dict(GND="GND", VDD="3.3V", SDA="SDA", SCL="SCL", INT="INT")
    pins.update(changes)
    return dict(kind="", device="sensor", value="", pkg="QFN", groups=[pins],
                nodes=list(pins.values()))


class ExpandedTests(unittest.TestCase):
    def setUp(self):
        self.board = dict(used={}, rails={"3.3V": 3.3})

    def test_dynamic_load_and_two_input_capacitors(self):
        info = {"U$3": sensor()}
        _, lines, active, _ = ex.expand(info, self.board, {"U$3"})
        self.assertEqual(active["U$3"]["supply"], "3.3V")
        self.assertIn("Bwx0 n0 0 I=V(n0)", lines[1])
        self.assertEqual(lines[2:], ["Cwx0b0 n3 0 5p", "Cwx0b1 n4 0 5p"])
        self.assertFalse(any("U$" in line for line in lines))

    def test_no_assumed_connection(self):
        info = {"J3": sensor(), "U1": sensor(GND="X"), "U2": sensor(VDD="X"),
                "U3": sensor(SDA="SCL"), "U4": sensor(), "U5": sensor(),
                "U6": dict(sensor(), pkg="HEADER"), "U7": dict(sensor(), value="DNP")}
        self.board["used"]["U4"] = "existing"
        self.assertEqual(ex.expand(info, self.board, set(info)-{"U5"})[1], [])

    def test_board_contact_mismatch(self):
        k = ("U3", "1")
        with patch.object(ex, "connectivity", return_value=({}, {"U3"}, {}, {k: "VDD"},
                                                          {k: [("SCL", None)]}, {})):
            self.assertEqual(ex.matched({}), set())

    def test_pack_keeps_individual_gates(self):
        groups = [{"1": "3.3V", "2": str(i)} for i in range(4)]
        info = {"R8": dict(device="RESISTOR_4PACK", kind="", value="10K Pack",
                           nodes=[n for g in groups for n in g.values()], groups=groups)}
        upd, _, _, packs = ex.expand(info, self.board, {"R8"})
        self.assertIn("R8", packs)
        self.assertEqual(upd["R8"]["kind"], "R")
        self.assertEqual(info["R8"]["kind"], "")
        groups[2]["1"] = "2"
        self.assertFalse(ex.expand(info, self.board, {"R8"})[3])

    def test_reject_unverified_cards(self):
        with self.assertRaisesRegex(ValueError, "model cards"):
            ex.simulate({}, (".MODEL unverified",))

    def test_zero_response_not_credited(self):
        self.board["loads"] = {"3.3V": [3.3, 3.29]}
        with patch.object(ex, "CARDS", ex.digest(b"")), \
                patch.object(ex, "features", return_value={"U1": sensor()}), \
                patch.object(ex, "matched", return_value={"U1"}), \
                patch.object(ex, "coupled", return_value=self.board):
            with self.assertRaisesRegex(ValueError, "no measured supply response"):
                ex.simulate({}, ())
        self.assertEqual(self.board["used"], {})

    def test_solver_failure_not_credited(self):
        with patch.object(ex, "CARDS", ex.digest(b"")), \
                patch.object(ex, "features", return_value={"U1": sensor()}), \
                patch.object(ex, "matched", return_value={"U1"}), \
                patch.object(ex, "coupled", side_effect=[self.board, RuntimeError("failed")]):
            with self.assertRaisesRegex(RuntimeError, "failed"):
                ex.simulate({}, ())
        self.assertEqual(self.board["used"], {})


if __name__ == "__main__":
    unittest.main()
