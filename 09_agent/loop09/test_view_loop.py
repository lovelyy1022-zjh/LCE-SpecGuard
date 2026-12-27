"""Synthetic ledger only. Node, when installed, runs the arithmetic shipped in the page."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import shutil
import subprocess
import unittest

spec = spec_from_file_location("loop_page", Path(__file__).with_name("view_loop.py"))
page = module_from_spec(spec)
spec.loader.exec_module(page)


def sample():
    def version(targets, state="empty"):
        return dict(sites=targets, offered=state != "empty", correct=state in {"success", "reject"},
                    written=state in {"success", "error"}, ok=state == "success",
                    secret="NEVER_EMBED_EXTRA")

    def row(i, truth, a, b, c, group="main"):
        return dict(id="case" + str(i), board="p01" if i < 4 else "p02", group=group,
                    kind="-".join(x.split(":")[0] for x in truth) or "clean", truth=truth,
                    templateFree="lost:R1" in truth, probe=["open:R9.2"] if i == 5 else [],
                    A=a, B=b, C=c, guards=[], barriers=[], preview=False, previewOK=False,
                    steps=[], devices=[], bill="0.0000012")

    lost = ["lost:R1"]
    three = lost + ["common:C7", "open:C6.1"]
    err = version(lost, "error")
    reject = version(lost, "reject")
    ok = version(lost, "success")
    clean = version([])
    rows = [
        row(0, [], clean, clean, version(["common:R8"])),
        row(1, lost, err, version(lost, "held"), ok),
        row(2, three, version(three, "success"), version(three, "reject"), reject),
        row(3, ["open:C3.2"], clean, clean, version(["open:C3.1"], "error")),
        row(4, [], clean, clean, clean, "residual"),
        row(5, ["open:R9.2"], version(["open:R9.2"]), version(["open:R9.2"]),
            version(["open:R9.2"]), "residual"),
    ]
    rows[2].update(guards=["guard"], barriers=["pending"], preview=True, previewOK=True,
                   steps=[dict(site="lost:R1", accepted=True, pending=True,
                               cause="cross-domain", residual=three[1:])],
                   devices=[dict(ref="C7", mode="demo", source="test", supported=False, violation=False)])
    return dict(model="示例模型", effort="synthetic", fees={"usd": "0.0000072", "calls": 2},
                rows=rows, seal="demonstration", private="NEVER_EMBED_EXTRA")


class ViewTests(unittest.TestCase):
    def test_escape_and_projection(self):
        data = sample()
        data["model"] = "</script><script>attack()</script>"
        text = page.render(data)
        self.assertNotIn("NEVER_EMBED_EXTRA", text)
        self.assertNotIn("<script>attack()", text)
        self.assertNotIn(".innerHTML", text)
        self.assertIn("default-src 'none'", text)
        self.assertEqual(text.count("</script>"), 2)
        self.assertIn("正式基线", text)
        self.assertIn("仅拦截", text)
        self.assertIn("完整闭环", text)

    def test_bad_data(self):
        data = sample()
        data["rows"].append(data["rows"][0])
        with self.assertRaises(ValueError):
            page.project(data)
        for bad in ["-1", "NaN", "Infinity"]:
            with self.assertRaises(ValueError):
                page.money(bad)
        data = sample()
        data["rows"][1]["C"]["ok"] = "false"
        with self.assertRaises(ValueError):
            page.render(data)

    def test_empty(self):
        data = sample()
        data["rows"] = []
        data["fees"]["usd"] = "0"
        self.assertEqual(page.project(data)["rows"], [])
        self.assertIn("不可估计", page.render(data))

    @unittest.skipUnless(shutil.which("node"), "Optional JS runtime")
    def test_actual_metrics(self):
        script = page.LOGIC + "\nconst data=" + json.dumps(page.project(sample())) + ";\n" + r"""
const assert=require('assert').deepStrictEqual;
const all=data.rows,rs=all.filter(r=>r.group==='main');
const c=metrics(rs,'C'), b=metrics(rs,'B');
assert(c.accuracy,[3,4]);assert(c.locate,[2,5]);assert(c.falseAlarm,[1,1]);
assert(c.refused,[1,2]);assert(c.repair,[1,3]);assert(c.error,[1,2]);
assert(c.positions,[1,1]);assert(c.missing,[1,2]);assert(c.triple,[0,1]);
assert(b.refused,[1,1]);assert(b.error,[0,0]);
assert(pair(rs,'A','B'),{blocked:[1,1],fixed:[0,1],lost:[1,1],newError:0,gained:0,dropped:1});
assert(pair(rs,'A','C').fixed,[1,1]);
assert(metrics(all.slice(4),'C').locate,[1,1]);
assert(metrics([],'A').locate,[0,0]);assert(ratio([0,0]),'不可估计');
assert(usd(cost(all),data.scale),'$0.0000072');
assert(missed(rs[3],'C'),['open:C3.2']);assert(extra(rs[3],'C'),['open:C3.1']);
const f={group:'main',version:'C',focus:'free'};
assert(count(all,r=>eligible(r,f)),2);
assert(count(all,r=>eligible(r,{...f,focus:'triple',board:'p01',search:'c7'})),1);
assert(count(all,r=>eligible(r,{...f,focus:'saved'})),1);
assert(count(all,r=>eligible(r,{...f,focus:'loss'})),1);
assert(count(all,r=>eligible(r,{...f,focus:'wrong',board:'p02'})),0);
"""
        run = subprocess.run(["node", "-"], input=script.encode(), capture_output=True, check=False)
        self.assertEqual(run.returncode, 0, run.stderr.decode("utf8", "replace"))


if __name__ == "__main__":
    unittest.main()
