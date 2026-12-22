"""任务书04阶段B：显式PCB同步核验/DRC差异/并发与外部修改（替身，不碰真实PCB）。"""
import importlib.util
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
_spec = importlib.util.spec_from_file_location("tx_base4b", ROOT / "tests" / "test_patch_transactions.py")
_base = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(_base)
FakeToolkit = _base.FakeToolkit
SETPARAM = _base.SETPARAM
BARRIERS_OK = {"persist": {"ok": True}, "consistent": {"ok": True}}

from lce_specguard.patch import PatchExecutor  # noqa: E402
from lce_specguard.toolkit import AgentToolkit  # noqa: E402
from lce_specguard.transaction import blocking_transactions  # noqa: E402
from lce_specguard.verification import diff_drc  # noqa: E402


class FakePCB:
    def __init__(self):
        self.components = {}   # des -> {footprint,layer,x,y,rotation,pads}
        self.lines = []
        self.vias = []
        self.net_names = set()
        self.drc_violations = []
        self.import_calls = 0
        self.import_mode = "success"  # success|noop|ok_false|none|barrier_bad|raise_after
        self.read_fail_after_import = False
        self._reads_since_import = 0
        self.import_entered = threading.Event()
        self.import_release = threading.Event()

    def read(self):
        if self.read_fail_after_import:
            self._reads_since_import += 1
            if self._reads_since_import > 1:
                raise RuntimeError("pcb read exploded")
        comps = []
        pads_all = []
        for des, c in self.components.items():
            pads = [{"padNumber": n, "net": net} for n, net in sorted(c["pads"].items())]
            comps.append({"primitiveId": "P-" + des, "designator": des, "footprint": c["footprint"],
                          "layer": c["layer"], "x": c["x"], "y": c["y"], "rotation": c["rotation"],
                          "padCount": len(pads), "pads": pads})
            for pd in pads:
                pads_all.append({"primitiveId": f"pad-{des}-{pd['padNumber']}", "padNumber": pd["padNumber"],
                                 "net": pd["net"], "designator": des, "x": 0, "y": 0, "layer": c["layer"]})
        return {"components": comps, "pads": pads_all, "lines": list(self.lines), "vias": list(self.vias),
                "netNames": sorted(self.net_names), "outline": {"count": 0, "bbox": None},
                "counts": {"components": len(comps)}}

    def do_import(self, sch_read):
        self.import_calls += 1
        mode = self.import_mode
        if mode == "ok_false":
            return {"ok": False, "barriers": BARRIERS_OK}
        if mode == "none":
            return None
        if mode == "barrier_bad":
            return {"ok": True, "barriers": {"persist": {"ok": True}, "consistent": {"ok": False}}}
        if mode == "noop":
            return {"ok": True, "barriers": BARRIERS_OK}
        # success / raise_after：真实落入 PCB 状态
        nets = {}
        for r in sch_read["netlist"]["rows"]:
            nets.setdefault(r["designator"], {})[str(r["pinNumber"])] = r.get("net")
            if r.get("net"):
                self.net_names.add(r["net"])
        for c in sch_read["components"]:
            des = c["designator"]
            self.components[des] = {"footprint": c.get("footprint") or "FP", "layer": 1,
                                    "x": c.get("x") or 0, "y": c.get("y") or 0, "rotation": c.get("rotation") or 0,
                                    "pads": dict(nets.get(des, {}))}
        self.drc_violations = [{"ruleName": "UnplacedComponent", "layerIds": [1], "net": "",
                                "obj1": {"designator": des}, "obj2": {}, "position": {"x": 0, "y": 0}, "errorType": "error"}
                               for des in sorted(self.components)]
        if mode == "raise_after":
            raise RuntimeError("timeout after import applied")
        result = {"ok": True, "barriers": BARRIERS_OK}
        if mode == "block":
            pass
        return result

    def drc(self):
        return {"detailed": {"state": "done", "totalCount": len(self.drc_violations), "violations": list(self.drc_violations)}}


class PcbSyncTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Path(self._tmp.name) / "transactions"
        self.fake = FakeToolkit()
        self.pcb = FakePCB()
        self.ex = PatchExecutor(self.fake, logger=lambda m: None, store_root=self.store)
        res = self.ex.apply(list(SETPARAM))
        assert res["status"] == "COMMITTED", res
        self.tid = res["transactionId"]

    def tearDown(self):
        self._tmp.cleanup()

    def _tk(self):
        tk = AgentToolkit.__new__(AgentToolkit)
        tk.project_id = self.fake.project_id; tk.schematic_name = "Schematic1"; tk.page_name = "P1"
        tk.page_uuid = "page-1"; tk.pcb_uuid = "pcb-1"; tk.trace = []; tk.log = lambda m: None
        tk._executor = None; tk.store_root = self.store; tk._tx_active_write = False
        tk.sch_read = self.fake.sch_read
        def dispatch(step, js=None, args=None, timeout_ms=180000):
            if "pcb_read" in step:
                return self.pcb.read()
            if "pcb_import" in step:
                if self.pcb.import_mode == "block":
                    self.pcb.import_entered.set()
                    self.pcb.import_release.wait(10)
                    self.pcb.import_mode = "success"
                return self.pcb.do_import(self.fake.sch_read())
            if "drc" in step:
                return self.pcb.drc()
            return {}
        tk._call = Mock(side_effect=dispatch)
        return tk

    def _stored_sync(self):
        tx = json.loads((self.store / self.tid / "transaction.json").read_text(encoding="utf-8"))
        return tx.get("pcbSync") or {}

    def test_p1_success_verified_imports_once(self):
        tk = self._tk()
        out = tk.pcb_import_changes(self.tid)
        self.assertTrue(out["ok"])
        self.assertEqual(1, self.pcb.import_calls)
        sync = self._stored_sync()
        self.assertTrue(sync.get("imported"))
        self.assertTrue(sync.get("syncVerified"))
        self.assertEqual({"U2", "R1", "C1"}, set(self.pcb.components))
        with self.assertRaises(RuntimeError):
            tk.pcb_import_changes(self.tid)
        self.assertEqual(1, self.pcb.import_calls)

    def test_p2_success_response_but_actual_missing_is_quarantined(self):
        self.pcb.import_mode = "noop"
        tk = self._tk()
        with self.assertRaises(RuntimeError):
            tk.pcb_import_changes(self.tid)
        sync = self._stored_sync()
        self.assertFalse(sync.get("imported"))
        self.assertTrue(sync.get("syncUnknown"))
        self.assertTrue(blocking_transactions(self.store, {"projectId": self.fake.project_id}))

    def test_p3_ok_false_failed_and_unknown_isolated(self):
        self.pcb.import_mode = "ok_false"
        tk = self._tk()
        with self.assertRaises(RuntimeError):
            tk.pcb_import_changes(self.tid)
        sync = self._stored_sync()
        self.assertTrue(sync.get("failed"))
        self.assertTrue(sync.get("syncUnknown"))
        self.assertFalse(sync.get("imported"))

    def test_p4_raise_after_import_quarantined(self):
        self.pcb.import_mode = "raise_after"
        tk = self._tk()
        with self.assertRaises(RuntimeError):
            tk.pcb_import_changes(self.tid)
        self.assertEqual({"U2", "R1", "C1"}, set(self.pcb.components))  # 实际已落入但结果未知
        self.assertTrue(self._stored_sync().get("syncUnknown"))

    def test_p5_concurrent_duplicate_imports_once(self):
        self.pcb.import_mode = "block"
        tk = self._tk()
        errors = []
        def first():
            try:
                tk.pcb_import_changes(self.tid)
            except Exception as e:  # noqa: BLE001
                errors.append(e)
        th = threading.Thread(target=first); th.start()
        self.assertTrue(self.pcb.import_entered.wait(10))
        with self.assertRaises(RuntimeError):
            tk.pcb_import_changes(self.tid)  # 并发第二请求被 syncUnknown 标记拒绝
        self.pcb.import_release.set(); th.join(10)
        self.assertEqual([], errors)
        self.assertEqual(1, self.pcb.import_calls)

    def test_p6_external_pcb_change_after_baseline_rejected_no_import(self):
        tk = self._tk()
        tk.capture_pcb_baseline(self.tid)
        self.pcb.components["UEXT"] = {"footprint": "X", "layer": 1, "x": 0, "y": 0, "rotation": 0, "pads": {}}
        with self.assertRaises(RuntimeError):
            tk.pcb_import_changes(self.tid)
        self.assertEqual(0, self.pcb.import_calls)

    def test_p8_simultaneous_concurrent_requests_import_once(self):
        import threading as _th
        self.pcb.import_mode = "block"
        tk = self._tk()
        results = []
        def go():
            try:
                tk.pcb_import_changes(self.tid)
                results.append("ok")
            except RuntimeError as e:
                results.append(f"rejected:{e}")
        threads = [_th.Thread(target=go) for _ in range(2)]
        for th in threads: th.start()
        # 等第一个进入导入阻塞，第二个应被原子锁拒绝
        self.assertTrue(self.pcb.import_entered.wait(10))
        for th in threads:
            if th.is_alive():
                pass
        self.pcb.import_release.set()
        for th in threads: th.join(10)
        self.assertEqual(1, self.pcb.import_calls)
        self.assertEqual(1, results.count("ok"))
        self.assertEqual(1, sum(1 for r in results if r.startswith("rejected")))

    def test_p9_evidence_save_failure_not_verified(self):
        tk = self._tk()
        tk._save_pcb_evidence = lambda *a, **k: False
        with self.assertRaises(RuntimeError):
            tk.pcb_import_changes(self.tid)
        sync = self._stored_sync()
        self.assertFalse(sync.get("imported"))
        self.assertTrue(sync.get("syncUnknown"))
        self.assertTrue(sync.get("evidencePersistFailed"))

    def test_p7_read_failure_after_success_response_quarantined(self):
        self.pcb.read_fail_after_import = True
        tk = self._tk()
        with self.assertRaises(RuntimeError):
            tk.pcb_import_changes(self.tid)
        self.assertTrue(self._stored_sync().get("syncUnknown"))


class DrcDiffTests(unittest.TestCase):
    def _v(self, rule, des, oid):
        return {"ruleName": rule, "layerIds": [1], "net": "", "obj1": {"primitiveId": oid, "designator": des},
                "obj2": {}, "position": {"x": 10.4, "y": 20.6}, "errorType": "error"}

    def test_same_count_different_violation_is_new_and_eliminated(self):
        d = diff_drc({"detailed": {"violations": [self._v("A", "U1", "x1")]}},
                     {"detailed": {"violations": [self._v("B", "U1", "x1")]}})
        self.assertEqual(1, len(d["new"])); self.assertEqual(1, len(d["eliminated"]))

    def test_id_change_same_semantic_is_existing(self):
        d = diff_drc({"detailed": {"violations": [self._v("A", "U1", "x1")]}},
                     {"detailed": {"violations": [self._v("A", "U1", "x999")]}})
        self.assertEqual(1, len(d["existing"])); self.assertEqual([], d["new"])

    def test_unavailable_drc(self):
        self.assertFalse(diff_drc(None, {"detailed": {"violations": []}})["available"])


class MappingCoverageReproTests(unittest.TestCase):
    def _sch(self, fp1="FP-A"):
        return {"components": {
            "U1": {"footprint": fp1, "properties": {}, "pins": [
                {"pinNumber": "1", "pinName": "1", "net": "3V3", "x": 0, "y": 0, "side": "left"},
                {"pinNumber": "2", "pinName": "2", "net": "GND", "x": 10, "y": 0, "side": "right"}]}},
            "nets": {"3V3": ["U1.1"], "GND": ["U1.2"]}}

    def _pcb(self, pads, fp="FP-A"):
        return {"components": {"U1": {"footprint": fp, "layer": 1, "x": 0, "y": 0, "rotation": 0, "pads": pads}},
                "netNames": ["3V3", "GND"], "lines": [], "vias": [], "outline": {},
                "padMappingAvailable": True, "fingerprint": "x"}

    def test_missing_one_pad_must_not_pass(self):
        from lce_specguard.verification import check_expected_pcb_changes
        before = self._pcb({})
        after = self._pcb({"1": "3V3"})  # pad2 缺失
        diff = {"addedComponents": [], "removedComponents": [], "padMappingAvailable": True}
        r = check_expected_pcb_changes(self._sch(), self._sch(), before, after, diff)
        self.assertNotEqual(True, r["passed"])

    def test_footprint_should_change_but_did_not_must_not_pass(self):
        from lce_specguard.verification import check_expected_pcb_changes
        before = self._pcb({"1": "3V3", "2": "GND"}, fp="FP-A")
        after = self._pcb({"1": "3V3", "2": "GND"}, fp="FP-A")  # PCB 封装未随原理图变化
        diff = {"addedComponents": [], "removedComponents": [], "padMappingAvailable": True}
        r = check_expected_pcb_changes(self._sch(fp1="FP-A"), self._sch(fp1="FP-B"), before, after, diff)
        self.assertNotEqual(True, r["passed"])


if __name__ == "__main__":
    unittest.main()
