"""Synthetic public rows only. Execute the page's arithmetic in Node when available."""
from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import shutil
import subprocess
import unittest

spec = spec_from_file_location("pair_page", Path(__file__).with_name("view_pair.py"))
page = module_from_spec(spec)
spec.loader.exec_module(page)


def sample():
    def arm(sites, state="", restored=0):
        written = state in ("correct", "wrong")
        return dict(sites=sites, preview=bool(state), previewOK=state in ("correct", "draft"),
                    offered=written, correct=state == "correct", written=written, ok=state == "correct",
                    commonPreview=restored, commonWritten=restored if written else 0, raw="PRIVATE_EXTRA")

    def row(i, truth, a, b, guards=(), group="main"):
        c = deepcopy(b)
        if guards:
            c.update(written=False, ok=False, commonWritten=0)
        return dict(id="case" + str(i), board="p01" if i < 3 else "p02", truth=truth, group=group,
                    kind="-".join(t.split(":")[0] for t in truth) or "clean", noPeer=i in (1, 2),
                    templateFree=i in (1, 2), through=False, freeThrough=False, nonRepeatThrough=False,
                    commonFault=any(t.startswith("common:") for t in truth),
                    A=a, B=b, C=c, probe=truth if group == "residual" else [],
                    guards=list(guards), barriers=["deferred"] if i == 4 else [],
                    steps=[], priorSteps=2, devices=[], bill="0.0000012", raw="PRIVATE_EXTRA")

    lost = ["lost:R1"]
    triple = lost + ["common:C7", "open:C6.1"]
    rows = [
        row(0, [], arm([]), arm(["common:R8"])),
        row(1, lost, arm(lost, "wrong"), arm(lost, "correct")),
        row(2, triple, arm(lost), arm(triple + ["open:C3.1"], "correct", 1), ["v1", "v2"]),
        row(3, ["open:C3.2"], arm([]), arm(["open:C3.1"], "wrong"), ["v1"]),
        row(4, ["common:C6"], arm([]), arm(["common:C6"], "draft", 1), ["v1"]),
        row(5, [], arm([]), arm([]), group="residual"),
        row(6, ["open:R9.2"], arm(["open:R9.2"]), arm(["open:R9.2"]), group="residual"),
    ]
    return dict(model="示例模型", effort="synthetic", fees={"usd": "0.0000084", "calls": 1},
                rows=rows, seal="synthetic", requests=["PRIVATE_EXTRA"])


class PairViewTests(unittest.TestCase):
    def test_escape_and_projection(self):
        data = sample()
        payload = "</script><script>alert('演示')</script>&"
        data["model"] = payload
        data["rows"][1]["steps"] = [dict(site="lost:R1", cause="drilled terminals", accepted=True,
                                        pending=False, residual=[], token="PRIVATE_EXTRA")]
        self.assertEqual(page.project(data)["rows"][1]["priorSteps"], 2)
        data["rows"][2]["guards"].append(payload)
        text = page.render(data)
        self.assertNotIn("PRIVATE_EXTRA", text)
        self.assertNotIn(payload, text)
        self.assertNotIn(".innerHTML", text)
        self.assertIn("default-src 'none'", text)
        self.assertEqual(text.count("</script>"), 2)
        raw = text.split('id="records">')[1].split("</script>")[0]
        self.assertEqual(json.loads(raw)["model"], payload)
        for label in ["上轮闭环", "联合求解", "反事实复核", "非重复通孔缺件", "等价预览未写出"]:
            self.assertIn(label, text)

    def test_reject_inconsistent_veto(self):
        data = sample()
        data["rows"][1]["guards"] = ["unapplied veto"]
        with self.assertRaisesRegex(ValueError, "only block"):
            page.project(data)
        data = sample()
        data["rows"][1]["C"]["sites"] = []
        with self.assertRaisesRegex(ValueError, "only block"):
            page.project(data)

    def test_bad_data(self):
        data = sample()
        data["rows"].append(data["rows"][0])
        with self.assertRaises(ValueError):
            page.project(data)
        for bad in ["-1", "NaN", "Infinity"]:
            with self.assertRaises(ValueError):
                page.money(bad)
        data = sample()
        data["rows"][2]["B"]["commonPreview"] = 2
        with self.assertRaises(ValueError):
            page.render(data)

    def test_empty(self):
        data = sample()
        data["rows"] = []
        data["fees"]["usd"] = "0"
        self.assertEqual(page.project(data)["rows"], [])
        self.assertIn("分母为零", page.render(data))

    @unittest.skipUnless(shutil.which("node"), "Optional JS runtime")
    def test_browser_arithmetic(self):
        script = page.LOGIC + "\nconst data=" + json.dumps(page.project(sample())) + ";\n" + r"""
const assert=require('assert').deepStrictEqual;
const all=data.rows,rs=all.filter(r=>r.group==='main');
const c=metrics(rs,'C'), b=metrics(rs,'B');
assert(c.accuracy,[4,5]);assert(c.falseAlarm,[1,1]);assert(c.alarm,[4,4]);assert(c.locate,[5,6]);
assert(c.allFound,[3,4]);assert(c.exact,[2,4]);assert(c.repair,[1,4]);assert(c.error,[0,1]);
assert(c.refused,[1,2]);assert(c.previewLoss,[2,3]);assert(c.previewSuccess,[3,4]);
assert(c.positions,[1,1]);assert(c.missing,[1,2]);assert(c.triple,[0,1]);assert(c.single,[1,1]);
assert(c.common,[0,2]);assert(c.commonPreview,[2,2]);assert(c.commonWritten,[0,2]);
assert(b.commonWritten,[1,2]);assert(b.refused,[0,2]);assert(b.error,[1,3]);
assert(pair(rs,'B','C').blocked,[1,1]);assert(pair(rs,'B','C').lost,[1,2]);
const v=vetoes(rs);
assert([v.flags,v.blocked,v.wrong,v.correct,v.already],[3,2,1,1,1]);
assert(v.reasons.get('v1'),{flags:3,blocked:2,wrong:1,correct:1});
assert(metrics(all.slice(5),'C').locate,[1,1]);
assert(metrics([],'A').locate,[0,0]);assert(ratio([0,0]),'');
assert(usd(cost(all),data.scale),'$0.0000084');
assert(missed(rs[3],'C'),['open:C3.2']);assert(extra(rs[3],'C'),['open:C3.1']);
const f={group:'main',version:'C'};
for(const [focus,n] of Object.entries({free:2,triple:1,noPeer:2,common:2,saved:1,loss:1,
                                      previewLoss:2,veto:2,inactive:1,guard:3,through:0})){
 assert(count(all,r=>eligible(r,{...f,focus})),n)
}
assert(count(all,r=>eligible(r,{...f,focus:'triple',board:'p01',search:'c7'})),1);
assert(eligible({...rs[1],through:true},{...f,focus:'through'}),true);
"""
        run = subprocess.run(["node", "-"], input=script.encode(), capture_output=True, check=False)
        self.assertEqual(run.returncode, 0, run.stderr.decode("utf8", "replace"))


if __name__ == "__main__":
    unittest.main()
