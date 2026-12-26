"""Offline tests. No network or unsealed design inputs are needed."""
from copy import deepcopy
import json
from pathlib import Path
import socket
import unittest
from unittest.mock import patch

import fresh_sources as fresh


LOCAL = fresh.HERE.parents[1] / "artifacts" / "reblind09" / "sources"


class TestReblindSources(unittest.TestCase):
    def setUp(self):
        for obj, name in ((socket, "getaddrinfo"), (socket.socket, "connect"),
                          (fresh.prior, "urlopen")):
            guard = patch.object(obj, name, side_effect=AssertionError("unexpected network"))
            guard.start()
            self.addCleanup(guard.stop)

    def test_exclusion_and_order(self):
        rows = fresh.projects()
        data = json.loads(fresh.MANIFEST.read_bytes())
        used, history = fresh.history()
        self.assertEqual(history, data["history"])
        self.assertEqual(len(history["manifests"]), 12)
        counts = history["uniqueCounts"]
        self.assertEqual((counts["repositories"], counts["revisions"], counts["files"]), (90, 96, 191))
        self.assertEqual(len(history["additionalReposExcluded"]), 4)
        self.assertEqual(len(rows), 8)
        self.assertEqual(len(set(x["repo"] for x in rows)), 8)
        self.assertEqual(data["selectionSHA256"], fresh.PLAN)
        for row in rows:
            self.assertNotIn(row["repo"].casefold(), used["repositories"])
            self.assertTrue(all(f["sha256"] not in used["files"] for f in row["files"].values()))
            self.assertIn(row["license"]["id"], ("CC-BY-SA-3.0", "CC-BY-SA-4.0"))
            fresh.exclude(used, row)

    def test_reject_historical_reuse_and_aliases(self):
        old, _ = fresh.history()
        for key, value in [("repo", "SparkFun/QWIIC_OPENLOG"),
                           ("stem", "Hardware/Adafruit KB2040"), ("stem", "TPA2016-Fallback"),
                           ("repo", "other/TMP102-revision"), ("commit", next(iter(old["revisions"]))),
                           ("sha256", next(iter(old["files"])))]:
            row = deepcopy(fresh.projects()[0])
            if key == "sha256":
                row["files"]["brd"]["sha256"] = value
            else:
                row[key] = value
            used = deepcopy(old)
            if value == "TPA2016-Fallback":
                fresh.exclude(used, fresh.projects()[0])
            with self.subTest(key=key), self.assertRaises(ValueError):
                fresh.exclude(used, row)

    def test_structural_limits(self):
        stats = dict(connectedRefs=50, rcRefs=5, icRefs=1, signals=3)
        with patch.object(fresh.prior, "structural", return_value=stats), \
                patch.object(fresh.blind, "eligible", return_value=[1, 2, 3]) as eligible:
            self.assertEqual(fresh.structural({})["eligible"], 3)
            eligible.return_value = [1, 2]
            with self.assertRaises(ValueError):
                fresh.structural({})
            eligible.return_value = [1, 2, 3]
            for n, rc in ((51, 5), (50, 4)):
                stats.update(connectedRefs=n, rcRefs=rc)
                with self.assertRaises(ValueError):
                    fresh.structural({})

    @unittest.skipUnless(LOCAL.exists(), "optional sealed copies absent")
    def test_all_bytes_and_corruption(self):
        pairs = fresh.read_pairs(LOCAL)
        self.assertEqual(list(pairs), [f"p{i:02}" for i in range(1, 9)])
        for pair in pairs.values():
            self.assertEqual(set(pair), {"sch", "brd"})
            self.assertGreaterEqual(len(fresh.blind.eligible(pair)), 3)
        read = Path.read_bytes
        target = LOCAL / "p01" / "board.sch"
        with patch.object(Path, "read_bytes", lambda p: read(p) + (b" " if p == target else b"")):
            with self.assertRaisesRegex(ValueError, "changed EAGLE"):
                fresh.read_pairs(LOCAL)


if __name__ == "__main__":
    unittest.main()
