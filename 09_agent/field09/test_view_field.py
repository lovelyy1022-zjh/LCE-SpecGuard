"""Only synthetic report rows. No data directories, external packages or service calls."""
from html.parser import HTMLParser
import unittest

import view_field as view


def row(i, **updates):
    value = dict(id=f"case-{i}", board="p01", group="main", kind="开路", truth=["R2"],
                 raw=[], sites=["R2"], written=True, restored=True, review=False,
                 function="模拟输入", bill="0.123456789", checked=1, total=2)
    return {**value, **updates}


def samples():
    return dict(rows=[
        row(1),
        row(2, truth=["R2", "R7"], raw=["R2", "R7"], sites=["R2", "C2"],
            restored=False, review=True),
        row(3, kind="对照", truth=[], raw=[], sites=[], written=False, restored=False),
        row(4, group="residual", board="p02", truth=[], sites=["R2"], restored=False),
        row(5, group="residual", board="p02", truth=["C1"], sites=[], written=False,
            restored=False, bill="1e-10"),
    ], ignored="never-shown")


class Parse(HTMLParser):
    def __init__(self, data):
        super().__init__()
        self.entries, self.dd, self.panels = [], None, {}
        self.page = view.render(data)
        self.feed(self.page)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "details":
            self.entries.append(attrs)
        if "data-panel" in attrs:
            self.group = attrs["data-panel"]
            self.panels[self.group] = {}
        if tag == "dd":
            self.dd = attrs["data-num"]

    def handle_data(self, data):
        if self.dd:
            self.panels[self.group][self.dd] = data
            self.dd = None


class TestView(unittest.TestCase):
    def test_group_denominators(self):
        page = Parse(samples())
        self.assertEqual(page.panels["main"], dict(match="2 / 3", hit="2 / 2", false="0 / 1",
                                                   fixed="1 / 2", wrong="1 / 2"))
        self.assertEqual(page.panels["residual"], dict(match="0 / 2", hit="0 / 1", false="1 / 1",
                                                       review="0 / 2"))
        self.assertNotIn("never-shown", page.page)
        self.assertEqual(len(page.entries), 5)
        self.assertEqual(sum(int(e["data-price"]) for e in page.entries), 4938271561)
        tags = [e["data-flags"].split() for e in page.entries]
        self.assertTrue({"miss", "extra", "wrong", "unrestored", "review", "hit"} <= set(tags[1]))
        self.assertNotIn("rawmiss", tags[1])
        self.assertNotIn("wrong", tags[3])
        self.assertNotIn("written", tags[3])

    def test_empty_and_reordered(self):
        empty = Parse(dict(rows=[]))
        for group in empty.panels.values():
            self.assertEqual(set(group.values()), {"—"})
        doc = Parse(dict(rows=[row(1, truth=["A", "B"], sites=["B", "A", "B"],
                                   written=False, restored=False)]))
        self.assertEqual(doc.panels["main"]["match"], "1 / 1")
        self.assertEqual(doc.panels["main"]["wrong"], "—")

    def test_escape_every_channel(self):
        dangerous = '"><img src=x onerror=alert(1)></script> & $rows'
        doc = Parse(dict(rows=[row(1, id=dangerous, board=dangerous, kind=dangerous,
                                   sites=[dangerous], raw=[dangerous], function=dangerous)]))
        self.assertNotIn("<img", doc.page)
        self.assertNotIn("fetch(", doc.page)
        self.assertIn("default-src 'none'", doc.page)
        self.assertEqual(doc.page.count("</script>"), 1)
        self.assertEqual(doc.entries[0]["data-kind"], dangerous)
        self.assertEqual(doc.entries[0]["data-board"], dangerous)

    def test_invalid_fields(self):
        for key, value in (("bill", "NaN"), ("bill", "-1"), ("group", "other"), ("review", 1),
                           ("total", -1), ("checked", True), ("sites", "R1"), ("truth", [None])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                view.render(dict(rows=[row(1, **{key: value})]))
        with self.assertRaises(ValueError):
            view.unique([("rows", []), ("rows", [])])


if __name__ == "__main__":
    unittest.main()
