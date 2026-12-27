"""Test branchwise09 using only artificial cases. Node is optional."""
from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import shutil
import subprocess
import unittest


spec = spec_from_file_location("branch_page", Path(__file__).with_name("view_branch.py"))
page = module_from_spec(spec)
spec.loader.exec_module(page)


def sample():
    def arm(sites, state="", restored=0):
        written = state in ("correct", "wrong")
        return dict(sites=sites, preview=bool(state), previewOK=state in ("correct", "draft", "reject"),
                    offered=written or state == "reject", correct=state in ("correct", "reject"),
                    written=written, ok=state == "correct", commonPreview=restored,
                    commonWritten=restored if written else 0, raw="UNUSED_PRIVATE_FIELD")

    def row(i, truth, a, c, guards=(), group="main"):
        b = deepcopy(a)
        if guards:
            b.update(written=False, ok=False, commonWritten=0)
        return dict(id="case" + str(i), board="p01" if i < 3 else "p02", truth=truth, group=group,
                    kind="-".join(t.split(":")[0] for t in truth) or "clean", noPeer=i in (1, 2, 5),
                    templateFree=i in (1, 2), through=i == 5, freeThrough=False, nonRepeatThrough=i == 5,
                    commonFault=any(t.startswith("common:") for t in truth),
                    A=a, B=b, C=c, probe=truth if group == "residual" else [],
                    guards=list(guards), barriers=["veto"] if i in (4, 6) else [],
                    sameCandidate=i in (2, 4, 6), steps=[], priorSteps=2, devices=[],
                    scan=dict(scanned=3, alerts=[dict(site="R7", reason=g, block=True) for g in guards]),
                    finalScan=dict(scanned=2, alerts=[dict(site="R6", reason="watch", block=False,
                                                          evidence="UNUSED_PRIVATE_FIELD")]),
                    individual=[dict(site="R1", reason="independent nominal", ok=True,
                                     trace="UNUSED_PRIVATE_FIELD")] if c["preview"] else [],
                    shared={"post": "UNUSED_PRIVATE_FIELD"} if i == 2 else {},
                    arbitration=[dict(site="R7", reason="review", cleared=i == 2)] if i in (2, 4, 6) else [],
                    bill="0.0000012", raw="UNUSED_PRIVATE_FIELD")

    lost = ["lost:R1"]
    triple = lost + ["common:C7", "open:C6.1"]
    rows = [
        row(0, [], arm([]), arm(["common:R8"])),
        row(1, lost, arm(lost, "wrong"), arm(lost, "correct"), ["v1"]),
        row(2, triple, arm(triple + ["open:C3.1"], "correct", 1),
            arm(triple + ["open:C3.1"], "correct", 1), ["v1", "v2"]),
        row(3, ["open:C3.2"], arm(["open:C3.1"], "wrong"), arm(["open:C3.1"])),
        row(4, ["common:C6"], arm(["common:C6"], "draft", 1), arm(["common:C6"], "reject", 1), ["v1"]),
        row(5, ["lost:C3"], arm([]), arm(["lost:C3"], "correct")),
        row(6, ["common:R7"], arm(["common:R7"], "correct", 1), arm(["common:R7"], "reject", 1)),
        row(7, [], arm([]), arm([]), group="residual"),
        row(8, ["open:R9.2"], arm(["open:R9.2"]), arm(["open:R9.2"]), group="residual"),
    ]
    return dict(model="示例模型", effort="synthetic", fees={"usd": "0.0000108", "calls": 1},
                rows=rows, seal="synthetic", requests=["UNUSED_PRIVATE_FIELD"])


class BranchViewTests(unittest.TestCase):
    def test_escape_and_projection(self):
        data = sample()
        payload = "</script><script>alert('演示')</script>&"
        r = data["rows"][2]
        r["arbitration"][0].update(reason=payload, token="UNUSED_PRIVATE_FIELD")
        r["scan"]["alerts"][0].update(reason=payload, evidence="UNUSED_PRIVATE_FIELD")
        r["steps"] = [dict(site="lost:R1", cause="drilled terminals", accepted=True,
                           pending=False, residual=[], token="UNUSED_PRIVATE_FIELD")]
        text = page.render(data)
        self.assertNotIn("UNUSED_PRIVATE_FIELD", text)
        self.assertNotIn(payload, text)
        self.assertNotIn(".innerHTML", text)
        self.assertIn("default-src 'none'", text)
        self.assertEqual(text.count("</script>"), 2)
        raw = text.split('id="records">')[1].split("</script>")[0]
        self.assertEqual(json.loads(raw)["rows"][2]["arbitration"][0]["reason"], payload)
        case = json.loads(raw)["rows"][2]
        self.assertEqual(case["sharedCount"], 1)
        self.assertTrue(case["individual"][0]["ok"])
        self.assertFalse(case["finalScan"]["alerts"][0]["block"])
        for title in ["正式基线", "残留否决", "器件仲裁", "C 审批", "救回前版误拒", "B 与 C 同候选"]:
            self.assertIn(title, text)

    def test_b_cannot_promote(self):
        data = sample()
        data["rows"][1]["B"]["written"] = True
        with self.assertRaisesRegex(ValueError, "only block"):
            page.project(data)

    def test_c_may_change_candidate(self):
        rows = page.project(sample())["rows"]
        self.assertFalse(rows[5]["B"]["preview"])
        self.assertTrue(rows[5]["C"]["ok"])
        self.assertTrue(rows[2]["sameCandidate"])
        self.assertFalse(rows[2]["B"]["written"])
        self.assertTrue(rows[2]["C"]["written"])

    def test_invalid_inputs(self):
        for key, val in [("arbitration", [dict(site="R1", reason="why", cleared="false")]),
                         ("scan", {"alerts": [], "scanned": -1}), ("priorSteps", -1)]:
            data = sample()
            data["rows"][0][key] = val
            with self.assertRaises(ValueError):
                page.project(data)
        data = sample()
        data["rows"].append(data["rows"][0])
        with self.assertRaises(ValueError):
            page.project(data)
        for bad in ["-1", "NaN", "Infinity"]:
            with self.assertRaises(ValueError):
                page.money(bad)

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
assert(c.accuracy,[6,7]);assert(c.falseAlarm,[1,1]);assert(c.alarm,[6,6]);assert(c.locate,[7,8]);
assert(c.allFound,[5,6]);assert(c.exact,[4,6]);assert(c.repair,[3,6]);assert(c.error,[0,3]);
assert(c.refused,[2,5]);assert(c.previewLoss,[2,5]);assert(c.previewSuccess,[5,6]);
assert(c.positions,[1,1]);assert(c.missing,[2,2]);assert(c.triple,[1,1]);assert(c.single,[2,2]);
assert(c.common,[1,3]);assert(c.commonPreview,[3,3]);assert(c.commonWritten,[1,3]);
assert(b.commonWritten,[1,3]);assert(b.refused,[1,2]);assert(b.error,[1,2]);
const ab=pair(rs,'A','B'),bc=pair(rs,'B','C');
assert(ab.blocked,[1,2]);assert(ab.lost,[1,2]);assert(ab.newRefusal,1);assert(ab.rescued,0);
assert(bc.blocked,[1,1]);assert(bc.refused,2);assert(bc.newRefusal,2);assert(bc.rescued,1);
assert(bc.gained,3);assert(bc.dropped,1);
const v=vetoes(rs);
assert([v.flags,v.blocked,v.wrong,v.correct,v.already],[3,2,1,1,1]);
assert(v.reasons.get('v1'),{flags:3,blocked:2,wrong:1,correct:1});
const q=review(rs);
assert([q.scanned,q.alerts,q.stops,q.votes,q.cleared,q.denied],[21,4,4,3,1,2]);
assert([q.shared,q.sharedRescue,q.extra,q.extraOK,q.extraWritten,q.replaced],[3,1,1,1,1,1]);
assert(metrics(all.slice(7),'C').locate,[1,1]);
assert(metrics([],'A').locate,[0,0]);assert(ratio([0,0]),'');
assert(usd(cost(all),data.scale),'$0.0000108');
assert(missed(rs[3],'C'),['open:C3.2']);assert(extra(rs[3],'C'),['open:C3.1']);
const f={group:'main',version:'C'};
for(const [focus,n] of Object.entries({free:2,triple:1,noPeer:3,common:3,saved:1,loss:1,same:3,
                                      previewLoss:2,veto:2,inactive:1,guard:3,through:1,
                                      newCandidate:2,additional:1,replaced:1,cleared:1,retained:2,rescue:1,prevented:1})){
 assert(count(all,r=>eligible(r,{...f,focus})),n)
}
assert(count(all,r=>eligible(r,{...f,focus:'triple',board:'p01',search:'c7'})),1);
"""
        run = subprocess.run(["node", "-"], input=script.encode(), capture_output=True, check=False)
        self.assertEqual(run.returncode, 0, run.stderr.decode("utf8", "replace"))


if __name__ == "__main__":
    unittest.main()

