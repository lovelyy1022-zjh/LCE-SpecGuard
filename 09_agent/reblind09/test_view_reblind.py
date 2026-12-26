"""Synthetic-only tests of the embedded dashboard and its filter data."""
from html.parser import HTMLParser
import json
import unittest

import view_reblind as view


def stage(written=False, ok=False):
    return dict(written=written, ok=ok)


def row(index, **overrides):
    base = dict(id=f"unit-{index}", board="p01", group="main", kind="开路",
                truth=["open:R1.1"], old=[], sites=["open:R1.1"], second=[],
                base=stage(), candidate=stage(True, True), final=stage(True, True),
                reason="模拟条件", missing=False, bill="0.00000001")
    return {**base, **overrides}


def sample():
    return dict(unused="hidden-public-field", rows=[
        row(1, base=stage(True, True)),
        row(2, truth=["lost:C2", "open:R1.1"], old=["lost:C2"], sites=["lost:C2", "lost:C2"],
            second=["open:R1.1"], missing=True, kind="联合", base=stage(True), candidate=stage(True),
            final=stage()),
        row(3, board="p02", kind="缺件", truth=["lost:C1"], sites=["lost:C7"],
            old=["lost:C1"], missing=True, final=stage()),
        row(4, board="p02", kind="对照", truth=[], old=[], sites=["lost:C3"], candidate=stage(True),
            final=stage(True)),
        row(5, board="p02", group="residual", kind="主支路", sites=[], old=[], second=["open:R1.1"]),
        row(6, board="p02", group="residual", kind="对照", truth=[], old=["lost:C1"], sites=[],
            second=["open:R1.1"], bill="1e-9")
    ])


class Result(HTMLParser):
    def __init__(self, data):
        super().__init__()
        self.page = view.render(data)
        self.entries, self.results, self.current = [], {}, None
        self.feed(self.page)

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "details":
            self.entries.append({k[5:]: v for k, v in attrs if k.startswith("data-")})
        if "data-panel" in fields:
            self.panel = fields["data-panel"]
            self.results[self.panel] = {}
        if "data-key" in fields:
            self.current = fields["data-key"]

    def handle_data(self, data):
        if self.current is not None:
            self.results[self.panel][self.current] = data
            self.current = None


class TestViewer(unittest.TestCase):
    def test_stage_denominators(self):
        doc = Result(sample())
        m = doc.results["main"]
        self.assertEqual(m["n"], "4")
        self.assertEqual(m["fault"], "3")
        self.assertEqual(m["base-bad"], "1/2 · 50.0%")
        self.assertEqual(m["candidate-bad"], "2/4 · 50.0%")
        self.assertEqual(m["candidate-ok"], "2/3 · 66.7%")
        self.assertEqual(m["final-ok"], "1/3 · 33.3%")
        self.assertEqual(m["final-bad"], "1/2 · 50.0%")
        self.assertEqual((m["blocked"], m["held"], m["stopped"]), ("2", "1", "1"))
        self.assertEqual(m["sites-binary"], "3/4 · 75.0%")
        self.assertEqual(m["sites-exact"], "1/4 · 25.0%")
        self.assertEqual(m["sites-hits"], "2/4 · 50.0%")
        self.assertNotIn("hidden-public-field", doc.page)

    def test_independent_residual_ignores_sites_and_writes(self):
        doc = Result(sample())
        r = doc.results["residual"]
        self.assertEqual(r["n"], "2")
        self.assertEqual(r["second-hits"], "1/1 · 100.0%")
        self.assertEqual(r["second-exact"], "1/2 · 50.0%")
        self.assertEqual(r["second-alerts"], "1/1 · 100.0%")
        self.assertEqual(r["old-hits"], "0/1 · 0.0%")
        self.assertNotIn("candidate-written", r)
        self.assertNotIn("sites-hits", r)

    def test_intersection_and_amounts(self):
        entries = Result(sample()).entries
        selected = [r for r in entries if {"missing", "blocked"} <= set(r["flags"].split())]
        self.assertEqual([r["board"] for r in selected], ["p01", "p02"])
        self.assertEqual(sum(int(r["price"]) for r in entries), 51)
        self.assertEqual(sum(json.loads(r["counts"])["stopped"] for r in selected), 1)
        self.assertEqual(sum(json.loads(r["counts"])["held"] for r in selected), 1)
        self.assertEqual(sum("bad-final" in r["flags"] for r in entries), 1)

    def test_empty_denominator(self):
        doc = Result({"rows": []})
        self.assertEqual(doc.results["main"]["base-bad"], "—")
        self.assertEqual(doc.results["residual"]["second-hits"], "—")
        no_write = Result({"rows":[row(1, final=stage(False, True))]})
        self.assertEqual(no_write.results["main"]["final-bad"], "—")
        self.assertEqual(no_write.results["main"]["final-ok"], "0/1 · 0.0%")

    def test_markup_is_data(self):
        unsafe = '"><img src=x onerror=alert(1)></script> & $rows'
        doc = Result({"rows":[row(1, id=unsafe, board=unsafe, kind=unsafe, truth=[unsafe],
                                 sites=[unsafe], second=[unsafe], reason=unsafe)]})
        self.assertEqual(doc.entries[0]["board"], unsafe)
        self.assertEqual(doc.entries[0]["kind"], unsafe)
        self.assertNotIn("<img", doc.page)
        self.assertEqual(doc.page.count("</script>"), 1)
        self.assertIn("default-src 'none'", doc.page)
        self.assertNotIn("fetch(", doc.page)

    def test_bad_inputs(self):
        for k, v in (("group", "test"), ("old", "x"), ("sites", [None]), ("final", stage(0)),
                     ("bill", "-1"), ("bill", "NaN"), ("bill", "inf"), ("missing", "False")):
            with self.subTest(key=k), self.assertRaises(ValueError):
                view.render({"rows": [row(1, **{k: v})]})
        with self.assertRaises(ValueError):
            view.unique([("old", []), ("old", [])])


if __name__ == "__main__":
    unittest.main()
