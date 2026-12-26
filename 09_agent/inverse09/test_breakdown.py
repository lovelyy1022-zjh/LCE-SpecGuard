"""Synthetic, in-memory examples only."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_breakdown import summarize


def stage(ok=False, written=False, **extras):
    return dict(written=written or ok, ok=ok, strict=ok, **extras)


def case(key, truth=(), guessed=(), group="main", final=None, trials=()):
    return dict(id=key, board="p01", kind=key, group=group, truth=list(truth),
                old=[], new=list(guessed), probe=[], recheck=list(guessed),
                common=any(s.startswith("common:") for s in truth),
                missing=any(s.startswith("lost:") for s in truth),
                unique=True, fixed=False, isolated=True, trials=list(trials),
                final=final or stage(), candidate=final or stage(), control=stage(), usage={})


def trial(ref, role, n, ok=True, missing=False):
    return dict(ref=ref, role=role, feasible=n, matches=n > 0, missing=missing,
                complete=ok, count=3, runs=2 if ok else 0, cache=int(ok))


def fixture():
    return {"rows": [
        case("normal", final=stage(True)),
        case("bad", guessed=["lost:C1"], final=stage(written=True)),
        case("lost", ["lost:C1"], ["lost:C1"], final=stage(True),
             trials=[trial("C1", "diagnostic", 2, missing=True)]),
        case("wrong", ["lost:C2"], ["lost:C1"],
             trials=[trial("C1", "bulk", 0, missing=True)]),
        case("multi", ["common:R1", "open:C3.1"], ["common:R1"],
             final=stage(written=True, restored=True), trials=[trial("R1", "led", 1)]),
        case("common", ["common:R2"], ["common:R2"], final=stage(True, restored=True)),
        case("res", ["lost:C2"], ["lost:C1"], "residual",
             trials=[trial("C2", "filter", 0, False, True)]),
    ]}


class BreakdownTests(unittest.TestCase):
    def test_normal_and_partial(self):
        data = summarize(fixture())
        s = data["scores"]["main"]["final"]
        self.assertEqual((s["faults"], s["ok"], s["legacyOk"]), (4, 2, 3))
        self.assertEqual((s["bad"], s["writes"], s["normalWrites"]), (2, 5, 2))
        self.assertEqual(s["common"], dict(cases=2, restored=2, restoredOnly=1,
                                           restoredAndComplete=1, complete=1))
        self.assertEqual(data["scores"]["multi"]["final"]["ok"], 0)

    def test_exact_and_recheck(self):
        data = summarize(fixture())
        s = data["sites"]["main"]["lost"]
        self.assertEqual((s["total"], s["exact"]["new"], s["released"], s["complete"]),
                         (2, 1, 1, 1))
        s = data["scores"]["residual"]["recheck"]
        self.assertEqual((s["detected"], s["located"], s["total"]), (1, 0, 1))
        self.assertEqual(data["sites"]["main"]["common"]["matchedTrials"]["linkedTruth"], 1)

    def test_spice_groups(self):
        stats = summarize(fixture())["spice"]
        self.assertEqual(stats["main"]["diagnostic"]["multiple"], 1)
        self.assertEqual(stats["main"]["functional"]["one"], 1)
        s = stats["all"]["all"]
        self.assertEqual((s["simulated"], s["cache"], s["failed"], s["zero"]), (6, 3, 1, 1))
        self.assertEqual((s["linkedRelease"], s["linkedComplete"]), (2, 1))

    def test_inconsistent(self):
        bad = fixture()
        bad["rows"].append(bad["rows"][0])
        with self.assertRaises(ValueError):
            summarize(bad)
        bad = fixture()
        bad["rows"][2]["trials"][0]["complete"] = False
        with self.assertRaises(ValueError):
            summarize(bad)

    def test_empty(self):
        self.assertEqual(summarize({"rows": []})["scores"]["isolated"]["final"]["faults"], 0)


if __name__ == "__main__":
    unittest.main()
