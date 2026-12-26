"""Synthetic tests only. No editor sessions or sample files."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from traces import diagnose, select
from verify_trace import accepted, signature


def track(key, x, a, b, layer=15):
    return dict(primitiveId=key, net="signal", startX=x, endX=x,
                startY=a, endY=b, layer=layer, lineWidth=6)


def state(lines, error_ids=()):
    errors = [dict(obj1=k, obj1Type="Track", errorType="No Connection") for k in error_ids]
    return dict(pcb=dict(lines=lines, components=[], pads=[], vias=[], netNames=["signal"],
                         outline={}, counts=dict(arcs=0)), pours=[], fills=0,
                drc=dict(detailed=dict(totalCount=len(errors), violations=errors)))


class MultiBoardRepairTests(unittest.TestCase):
    def setUp(self):
        self.a = track("a", 12.3, 0, 30)
        self.b = track("b", 12.3, 120, 80)
        self.other = track("c", 25, 19, 55)
        self.before = state([track("original", 12.3, 0, 120), self.other])
        self.broken = state([self.a, self.b, self.other], ["a", "b"])

    def test_new_geometry_and_missing_open(self):
        plan = diagnose(self.broken)
        self.assertEqual((plan[0]["layer"], plan[0]["evidence"]), (15, 2))
        self.assertEqual(plan[0]["ends"], [[12.3,30],[12.3,80]])
        self.assertFalse(diagnose(self.before))
        self.assertEqual(diagnose(state([self.a,self.b]))[0]["evidence"], 0)
        with self.assertRaises(ValueError):
            diagnose(state([self.a,self.b], ["unrelated"]))

    def test_translated_artwork_is_one_layout(self):
        shifted = state([track("new", 112.3, 500, 620), track("new2", 125, 519, 555)])
        self.assertEqual(signature(self.before), signature(shifted))
        shifted["pcb"]["lines"][1]["layer"] = 2
        self.assertNotEqual(signature(self.before), signature(shifted))

    def test_precise_endpoints_and_rejections(self):
        self.b["startX"] += 1e-13
        self.assertEqual(len(diagnose(self.broken)), 1)
        for change in (dict(net="different"), dict(layer=16), dict(lineWidth=8),
                       dict(startX=14), dict(endY=24)):
            with self.assertRaises(ValueError):
                diagnose(state([self.a, dict(self.b, **change)], ["a","b"]))
        self.broken["pcb"]["vias"].append(dict(x=12.3,y=80))
        with self.assertRaises(ValueError):
            diagnose(self.broken)

    def test_reject_false_repair_and_unselected_drift(self):
        args = (self.before, self.broken, self.broken)
        options = (select(self.before["pcb"]), diagnose(self.broken))
        result = accepted(*args, self.before, self.before, *options)
        self.assertTrue(result["sameSegments"])
        for change in ("pads","lines","DRC"):
            altered = deepcopy(self.before)
            if change == "pads":
                altered["pcb"]["pads"].append({"x": 42})
            elif change == "lines":
                altered["pcb"]["lines"][1]["primitiveId"] = "foreign"
            else:
                altered["drc"] = self.broken["drc"]
            with self.assertRaises(ValueError):
                accepted(*args, self.before, altered, *options)
        with self.assertRaises(ValueError):
            accepted(self.before, self.before, self.before, self.before, self.before, *options)


if __name__ == "__main__":
    unittest.main()
