"""任务书 03B 回归：PCB 同步响应分类/中断隔离/身份完整性 + 评测 verdict 严格类型。
全部临时库+替身，不碰真实 PCB。"""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
_spec = importlib.util.spec_from_file_location("tx_base3b", ROOT / "tests" / "test_patch_transactions.py")
_base = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(_base)
FakeToolkit = _base.FakeToolkit
SETPARAM = _base.SETPARAM
BARRIERS_OK = {"persist": {"ok": True}, "consistent": {"ok": True, "timeout": False}}

from lce_specguard.patch import PatchExecutor  # noqa: E402
from lce_specguard.toolkit import AgentToolkit  # noqa: E402
from lce_specguard.transaction import blocking_transactions, mark_pcb_sync  # noqa: E402


class SyncResponseBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Path(self._tmp.name) / "transactions"
        self.fake = FakeToolkit()
        self.ex = PatchExecutor(self.fake, logger=lambda m: None, store_root=self.store)
        res = self.ex.apply(list(SETPARAM))
        assert res["status"] == "COMMITTED", res
        self.tid = res["transactionId"]

    def tearDown(self):
        self._tmp.cleanup()

    def _tk(self, call_return=None, call_side=None, **identity_over):
        tk = AgentToolkit.__new__(AgentToolkit)
        tk.project_id = identity_over.get("project_id", self.fake.project_id)
        tk.schematic_name = identity_over.get("schematic_name", "Schematic1")
        tk.page_name = identity_over.get("page_name", "P1")
        tk.page_uuid = identity_over.get("page_uuid", "page-1")
        tk.pcb_uuid = identity_over.get("pcb_uuid", "pcb-1")
        tk.trace = []; tk.log = lambda m: None; tk._executor = None
        tk.store_root = self.store; tk._tx_active_write = False
        tk.sch_read = self.fake.sch_read
        # 按步骤分发：pcb_read/drc 走空板替身，导入状态在首次导入后变为已同步（含全部器件）
        _state = {"imported": False}
        def _dispatch(step, js=None, args=None, timeout_ms=180000):
            if "pcb_read" in step:
                if _state["imported"]:
                    comps, pads = [], []
                    for des, c in self.fake.components.items():
                        plist = [{"padNumber": p["pinNumber"], "net": p.get("net")} for p in c["pins"]]
                        comps.append({"primitiveId": "P-" + des, "designator": des, "footprint": "FP", "layer": 1,
                                      "x": 0, "y": 0, "rotation": 0, "padCount": len(plist), "pads": plist})
                    return {"components": comps, "pads": pads, "lines": [], "vias": [], "netNames": ["3V3", "I2C_SCL", "VBUS", "GND"], "outline": {"count": 0}, "counts": {}}
                return {"components": [], "pads": [], "lines": [], "vias": [], "netNames": [], "outline": {"count": 0}, "counts": {}}
            if "drc" in step:
                return {"detailed": {"state": "done", "totalCount": 0, "violations": []}}
            if call_side is not None:
                return call_side(step, js, args, timeout_ms) if False else call_side()
            _state["imported"] = True
            return call_return
        tk._call = Mock(side_effect=_dispatch)
        return tk

    def _stored(self):
        f = self.store / self.tid / "transaction.json"
        return json.loads(f.read_text(encoding="utf-8"))


class PcbSyncResponseTests(SyncResponseBase):
    def test_b1_success_response_marks_imported_once(self):
        tk = self._tk(call_return={"ok": True, "barriers": BARRIERS_OK})
        out = tk.pcb_import_changes(self.tid)
        self.assertTrue(out["ok"])
        self.assertEqual(1, sum(1 for c in tk._call.call_args_list if "pcb_import" in str(c.args[0] if c.args else "")))
        sync = self._stored().get("pcbSync") or {}
        self.assertTrue(sync.get("imported"))
        self.assertFalse(sync.get("syncUnknown"))
        with self.assertRaises(RuntimeError):
            tk.pcb_import_changes(self.tid)  # 重复拒绝
        self.assertEqual(1, sum(1 for c in tk._call.call_args_list if "pcb_import" in str(c.args[0] if c.args else "")))

    def test_b2_ok_false_not_marked_success_and_ticket_burned(self):
        # 03B收尾：操作失败(ok=false)与工程最终状态未确认是两个维度，必须同时成立并隔离
        tk = self._tk(call_return={"ok": False, "barriers": BARRIERS_OK})
        with self.assertRaises(RuntimeError):
            tk.pcb_import_changes(self.tid)
        self.assertEqual(1, sum(1 for c in tk._call.call_args_list if "pcb_import" in str(c.args[0] if c.args else "")))
        sync = self._stored().get("pcbSync") or {}
        self.assertFalse(sync.get("imported"))
        self.assertTrue(sync.get("failed"))
        self.assertTrue(sync.get("syncUnknown"))  # 未证明工程未改变 → 状态未确认
        self.assertTrue(blocking_transactions(self.store, {"projectId": self.fake.project_id}))
        with self.assertRaises(RuntimeError):
            tk.pcb_import_changes(self.tid)  # 失败票据不可随意重用
        self.assertEqual(1, sum(1 for c in tk._call.call_args_list if "pcb_import" in str(c.args[0] if c.args else "")))
        # 跨页面同工程写入必须被隔离（实际写入零）
        fake2 = FakeToolkit(); fake2.page_name = "P2"
        ex2 = PatchExecutor(fake2, logger=lambda m: None, store_root=self.store)
        res2 = ex2.apply(list(SETPARAM))
        self.assertNotEqual("COMMITTED", res2["status"])
        self.assertEqual(0, fake2.writes)

    def test_b11_invalid_persist_variants_unknown_and_isolated(self):
        # 指挥方四变体：persist=False/[]/"failed"/{"ok":None} 均不得判成功
        from lce_specguard.verification import parse_pcb_sync_response
        for bad in (False, [], "failed", {"ok": None}, {}):
            cls, _why = parse_pcb_sync_response(
                {"ok": True, "barriers": {"persist": bad, "consistent": {"ok": True}}})
            self.assertEqual("unknown", cls, f"persist={bad!r}")
        # toolkit 层（任选一变体走完整落账）：imported=false 且 syncUnknown=true 且被隔离
        tk = self._tk(call_return={"ok": True, "barriers": {"persist": False, "consistent": {"ok": True}}})
        with self.assertRaises(RuntimeError):
            tk.pcb_import_changes(self.tid)
        sync = self._stored().get("pcbSync") or {}
        self.assertFalse(sync.get("imported"))
        self.assertTrue(sync.get("syncUnknown"))
        self.assertTrue(blocking_transactions(self.store, {"projectId": self.fake.project_id}))

    def test_b3_none_response_unknown_and_isolated(self):
        tk = self._tk(call_return=None)
        with self.assertRaises(RuntimeError):
            tk.pcb_import_changes(self.tid)
        sync = self._stored().get("pcbSync") or {}
        self.assertFalse(sync.get("imported"))
        self.assertTrue(sync.get("syncUnknown"))
        blockers = blocking_transactions(self.store, {"projectId": self.fake.project_id})
        self.assertTrue(blockers)
        with self.assertRaises(RuntimeError):
            tk.pcb_import_changes(self.tid)
        self.assertEqual(1, sum(1 for c in tk._call.call_args_list if "pcb_import" in str(c.args[0] if c.args else "")))

    def test_b4_missing_fields_unknown_and_isolated(self):
        tk = self._tk(call_return={})
        with self.assertRaises(RuntimeError):
            tk.pcb_import_changes(self.tid)
        sync = self._stored().get("pcbSync") or {}
        self.assertFalse(sync.get("imported"))
        self.assertTrue(sync.get("syncUnknown"))

    def test_b5_barrier_failure_unknown_not_success(self):
        bad = {"ok": True, "barriers": {"persist": {"ok": True}, "consistent": {"ok": False, "timeout": True}}}
        tk = self._tk(call_return=bad)
        with self.assertRaises(RuntimeError):
            tk.pcb_import_changes(self.tid)
        sync = self._stored().get("pcbSync") or {}
        self.assertFalse(sync.get("imported"))
        self.assertTrue(sync.get("syncUnknown"))

    def test_b6_call_exception_unknown_and_isolated(self):
        tk = self._tk(call_side=RuntimeError("editor crashed during import"))
        with self.assertRaises(RuntimeError):
            tk.pcb_import_changes(self.tid)
        sync = self._stored().get("pcbSync") or {}
        self.assertTrue(sync.get("syncUnknown"))
        self.assertTrue(blocking_transactions(self.store, {"projectId": self.fake.project_id}))

    def test_b7_interrupted_sync_unknown_blocks_project_writes(self):
        # 模拟进程在标记 syncUnknown=true 后死亡（无隔离记录）：重启后应识别并阻断同工程写入
        mark_pcb_sync(self.store, self.tid, imported=False, fingerprint=None, sync_unknown=True)
        blockers = blocking_transactions(self.store, {"projectId": self.fake.project_id, "schematicName": "Schematic1", "pageName": "P2"})
        self.assertTrue(any(b.get("transactionId") == self.tid for b in blockers))
        fake2 = FakeToolkit()
        ex2 = PatchExecutor(fake2, logger=lambda m: None, store_root=self.store)
        res = ex2.apply(list(SETPARAM))
        self.assertNotEqual("COMMITTED", res["status"])
        self.assertEqual(0, fake2.writes)

    def test_b8_incomplete_current_identity_rejected(self):
        tk = self._tk(call_return={"ok": True, "barriers": BARRIERS_OK}, page_name="")
        with self.assertRaises(RuntimeError):
            tk.pcb_import_changes(self.tid)
        self.assertEqual(0, tk._call.call_count)

    def test_b9_ticket_missing_page_uuid_rejected(self):
        f = self.store / self.tid / "transaction.json"
        tx = json.loads(f.read_text(encoding="utf-8"))
        tx["identity"].pop("pageUuid", None)
        f.write_text(json.dumps(tx, ensure_ascii=False, indent=2), encoding="utf-8")
        tk = self._tk(call_return={"ok": True, "barriers": BARRIERS_OK})
        with self.assertRaises(RuntimeError):
            tk.pcb_import_changes(self.tid)
        self.assertEqual(0, tk._call.call_count)

    def test_b10_ordinary_paths_zero_imports(self):
        self.assertEqual(0, self.fake.pcb_import_calls)  # 普通 COMMITTED（setUp）未导入
        r = self.ex.apply(list(SETPARAM), dry_run=True)
        self.assertEqual(0, self.fake.pcb_import_calls)


class VerdictStrictnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("bm_3b", ROOT / "scripts" / "benchmark_models.py")
        cls.bm = importlib.util.module_from_spec(spec); spec.loader.exec_module(cls.bm)

    def _good(self, demo=True, **over):
        p = {"applied": 3, "closedLoop": True, "ercErrorCount": 0, "rollbackConsistent": True,
             "transactionStatus": "ROLLED_BACK" if demo else "COMMITTED", "transactionId": "tx-1",
             "executionSuccess": True, "ercPassed": True, "netlistReadPassed": True,
             "expectedChangesPassed": True, "rollbackVerified": True,
             "manualReviewRequired": False, "rollbackAfterVerify": demo,
             "semanticRepairVerified": None}
        p.update(over)
        return p

    def test_c1_four_reproduced_counterexamples(self):
        v = self.bm.patch_block_verdict
        self.assertEqual("incomplete", v(self._good(ercPassed=None))[0])
        self.assertEqual("failed", v(self._good(ercErrorCount=2))[0])
        self.assertEqual("failed", v(self._good(applied=0))[0])
        self.assertEqual("incomplete", v(self._good(manualReviewRequired=None))[0])

    def test_c2_bool_fields_null_str_number_rejected(self):
        for key in ("executionSuccess", "ercPassed", "netlistReadPassed", "expectedChangesPassed",
                    "rollbackVerified", "rollbackConsistent", "rollbackAfterVerify", "manualReviewRequired"):
            for bad in (None, "true", 1):
                verdict, _ = self.bm.patch_block_verdict(self._good(**{key: bad}))
                self.assertNotEqual("passed", verdict, f"{key}={bad!r} -> {verdict}")

    def test_c3_counts_strict_types_and_values(self):
        v = self.bm.patch_block_verdict
        self.assertEqual("failed", v(self._good(applied=-1))[0])
        self.assertEqual("incomplete", v(self._good(applied=1.5))[0])
        self.assertEqual("incomplete", v(self._good(applied=True))[0])
        self.assertEqual("incomplete", v(self._good(applied="3"))[0])
        self.assertEqual("failed", v(self._good(ercErrorCount=-1))[0])
        self.assertEqual("incomplete", v(self._good(ercErrorCount=0.0))[0])
        self.assertEqual("incomplete", v(self._good(ercErrorCount=False))[0])
        self.assertEqual("incomplete", v(self._good(ercErrorCount="0"))[0])

    def test_c4_valid_demo_and_ordinary_still_pass(self):
        v = self.bm.patch_block_verdict
        self.assertEqual("passed", v(self._good())[0])
        self.assertEqual("passed", v(self._good(demo=False, rollbackVerified=False, rollbackConsistent=False))[0])

    def test_c5_independent_fields_override_closed_loop_summary(self):
        v = self.bm.patch_block_verdict
        # closedLoop=true 但独立字段为 null -> 不得通过（汇总不能替代证据）
        self.assertNotEqual("passed", v(self._good(netlistReadPassed=None))[0])
        # 独立字段全过但 closedLoop=false -> 矛盾，不得通过
        self.assertNotEqual("passed", v(self._good(closedLoop=False))[0])


if __name__ == "__main__":
    unittest.main()
