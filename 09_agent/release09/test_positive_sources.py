"""Manifest checks use local metadata only. XML tests run separately on the verified cache."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import unittest
from unittest.mock import patch

spec = spec_from_file_location("positive_check", Path(__file__).with_name("publish_positive_sources.py"))
supp = module_from_spec(spec)
spec.loader.exec_module(supp)


class PositiveTest(unittest.TestCase):
    def test_cohort(self):
        rows = supp.projects()
        self.assertEqual([r["id"] for r in rows], ["z01"])
        self.assertEqual(rows[0]["structure"], dict(elements=19, eligible=6, orderAny=5,
                                                    orderEligible=5, withMaker=0))
        self.assertEqual(rows[0]["license"]["id"], "GPL-3.0")

    def test_every_attempt_excluded(self):
        data = supp.extra.checked(supp.MANIFEST, supp.PIN)
        prior = supp.main.exclusions()["repositories"]
        after = supp.exclusions()
        selection = data["selection"]
        self.assertEqual(after["repositories"] - prior, set(selection["inventory"]))
        for item in selection["candidates"]:
            self.assertIn(item["commit"], after["revisions"])
            for digest in selection["inventory"][item["repo"].lower()].values():
                self.assertIn(digest, after["files"])

    def test_mismatch(self):
        with self.assertRaisesRegex(ValueError, "design changed"):
            supp.verify(supp.projects()[0], {"sch": b"changed", "brd": b"changed"})
        with self.assertRaisesRegex(ValueError, "ledger changed"):
            supp.extra.checked(supp.MANIFEST, "0" * 64)

    def test_reused_geometry(self):
        data = supp.extra.checked(supp.MANIFEST, supp.PIN)
        geometry = next(iter(supp.layouts().values()))
        data["projects"][0]["patterns"] = geometry
        real = supp.extra.checked

        def substitute(path, pin):
            return data if path == supp.MANIFEST else real(path, pin)

        with patch.object(supp.extra, "checked", substitute), self.assertRaisesRegex(
                ValueError, "reused geometry"):
            supp.projects()


if __name__ == "__main__":
    unittest.main()

