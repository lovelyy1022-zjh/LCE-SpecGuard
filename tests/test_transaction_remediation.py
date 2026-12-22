"""任务书 03A 整改回归：普通提交零隐式导入、票据严格校验、工程级隔离全入口、评测矛盾证据。
全部用临时事务库与有状态替身（票据自建，不依赖本机历史日志，不碰真实 PCB）。"""
import copy
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
_spec = importlib.util.spec_from_file_location("tx_base", ROOT / "tests" / "test_patch_transactions.py")
_base = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(_base)
FakeToolkit = _base.FakeToolkit
SETPARAM = _base.SETPARAM

from lce_specguard.patch import PatchExecutor  # noqa: E402
from lce_specguard.transaction import TransactionRecord, resolve_isolation  # noqa: E402
from lce_specguard.toolkit import AgentToolkit  # noqa: E402


class RemediationBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Path(self._tmp.name) / "transactions"
        self.fake = FakeToolkit()
        self.ex = PatchExecutor(self.fake, logger=lambda m: None, store_root=self.store)

    def tearDown(self):
        self._tmp.cleanup()

    def _value(self):
        return self.fake.components["C1"]["otherProperty"].get("Voltage Rating")


class OrdinaryCommitTests(RemediationBase):
    def test_r1_ordinary_commit_no_implicit_pcb_import(self):
        res = self.ex.apply(list(SETPARAM))
        self.assertEqual("COMMITTED", res["status"])
        self.assertEqual("6.3V", self._value())
        self.assertEqual(0, self.fake.pcb_import_calls)
        self.assertFalse(res["pcb"]["requested"])
        self.assertFalse(res["pcb"]["imported"])

    def test_r1_demo_and_verify_fail_also_zero_import(self):
        r_demo = self.ex.apply(list(SETPARAM), rollback_after_verify=True)
        self.assertEqual(0, self.fake.pcb_import_calls)
        self.fake.erc_mode = "error"
        r_fail = self.ex.apply(list(SETPARAM))
        self.assertEqual(0, self.fake.pcb_import_calls)
        self.assertFalse(r_fail["pcb"]["requested"])

    def test_r1_no_typeerror_retry_fallback(self):
        # 旧实现对无参 pcb_import_changes 的 TypeError 会盲目重试一次零参调用；
        # 普通提交路径现在根本不触碰导入接口，此替身导入方法故意只接受票据参数形状。
        def strict_import(self_tk=None, verified_by_transaction=None):
            self.fake.pcb_import_calls += 1
            return {"ok": True}
        self.fake.pcb_import_changes = strict_import.__get__(self.fake, FakeToolkit)
        res = self.ex.apply(list(SETPARAM))
        self.assertEqual("COMMITTED", res["status"])
        self.assertEqual(0, self.fake.pcb_import_calls)


def _make_committed_ticket(store, fake, ex):
    """用替身执行一笔普通提交，返回其真实事务记录 ID。"""
    res = ex.apply(list(SETPARAM))
    assert res["status"] == "COMMITTED", res
    return res["transactionId"]


def _bare_toolkit(store_root, project_id="fake-project-uuid", schematic="Schematic1", page="P1", pcb="pcb-1", fake_for_reads=None, store=None):
    tk = AgentToolkit.__new__(AgentToolkit)
    tk.project_id = project_id
    tk.schematic_name = schematic
    tk.page_name = page
    tk.page_uuid = "page-1"
    tk.pcb_uuid = pcb
    tk.trace = []
    tk.log = lambda m: None
    tk._executor = None
    tk.store_root = store or store_root
    tk._tx_active_write = False
    _st = {"imported": False}
    def _dispatch2(step, js=None, args=None, timeout_ms=180000):
        if "pcb_read" in step:
            if _st["imported"] and fake_for_reads is not None:
                comps = []
                for des, c in fake_for_reads.components.items():
                    plist = [{"padNumber": p["pinNumber"], "net": p.get("net")} for p in c["pins"]]
                    comps.append({"primitiveId": "P-" + des, "designator": des, "footprint": "FP", "layer": 1,
                                  "x": 0, "y": 0, "rotation": 0, "padCount": len(plist), "pads": plist})
                return {"components": comps, "pads": [], "lines": [], "vias": [], "netNames": ["3V3", "I2C_SCL", "VBUS", "GND"], "outline": {"count": 0}, "counts": {}}
            return {"components": [], "pads": [], "lines": [], "vias": [], "netNames": [], "outline": {"count": 0}, "counts": {}}
        if "drc" in step:
            return {"detailed": {"state": "done", "totalCount": 0, "violations": []}}
        _st["imported"] = True
        return {"ok": True, "barriers": {"persist": {"ok": True}, "consistent": {"ok": True}}}
    tk._call = Mock(side_effect=_dispatch2)
    if fake_for_reads is not None:
        tk.sch_read = fake_for_reads.sch_read
    # PatchExecutor(self) 的默认 store_root 需指向临时库：用实例属性覆盖 _executor 工厂
    def _executor():
        return PatchExecutor(tk, logger=lambda m: None, store_root=store or store_root)
    tk._make_executor = _executor
    return tk


class TicketValidationTests(RemediationBase):
    def _toolkit_for(self, **kw):
        tk = _bare_toolkit(self.store, fake_for_reads=self.fake, store=self.store, **kw)
        # pcb_import_changes 内部计算指纹需 sch_read 落到替身；并让其 store 解析走临时库
        orig = AgentToolkit.pcb_import_changes
        def call(ticket=None, _orig=orig, _tk=tk):
            # 临时把 PatchExecutor(self) 的默认存储指向测试库
            import lce_specguard.patch as _p
            real_init = _p.PatchExecutor.__init__
            def patched_init(self2, toolkit, logger=None, store_root=None):
                real_init(self2, toolkit, logger=logger, store_root=store_root or self.store)
            _p.PatchExecutor.__init__ = patched_init
            try:
                return _orig(_tk, ticket)
            finally:
                _p.PatchExecutor.__init__ = real_init
        return tk, call

    def test_r2a_rolled_back_ticket_rejected_same_project(self):
        res = self.ex.apply(list(SETPARAM), rollback_after_verify=True)
        self.assertEqual("ROLLED_BACK", res["status"])
        tk, call = self._toolkit_for()
        with self.assertRaises(RuntimeError):
            call(res["transactionId"])
        self.assertEqual([], tk._call.call_args_list)

    def test_r2b_other_project_ticket_rejected(self):
        tid = _make_committed_ticket(self.store, self.fake, self.ex)
        tk, call = self._toolkit_for(project_id="different-project", pcb="other-board")
        with self.assertRaises(RuntimeError):
            call(tid)
        self.assertEqual([], tk._call.call_args_list)

    def test_r2c_valid_ticket_imports_once_then_duplicate_rejected(self):
        tid = _make_committed_ticket(self.store, self.fake, self.ex)
        tk, call = self._toolkit_for()
        out = call(tid)
        self.assertTrue(out.get("ok"))  # 成功响应须含 barriers（03B 起mock按真实契约返回）
        self.assertEqual(1, sum(1 for c in tk._call.call_args_list if "pcb_import" in str(c.args[0] if c.args else "")))
        with self.assertRaises(RuntimeError):
            call(tid)  # 重复请求不得重复导入
        self.assertEqual(1, sum(1 for c in tk._call.call_args_list if "pcb_import" in str(c.args[0] if c.args else "")))

    def test_r2d_stale_fingerprint_after_project_change_rejected(self):
        tid = _make_committed_ticket(self.store, self.fake, self.ex)
        self.fake.components["C1"]["otherProperty"]["Voltage Rating"] = "25V"  # 工程已变化
        tk, call = self._toolkit_for()
        with self.assertRaises(RuntimeError):
            call(tid)
        self.assertEqual([], tk._call.call_args_list)

    def test_r2e_wrong_page_ticket_rejected(self):
        tid = _make_committed_ticket(self.store, self.fake, self.ex)
        tk, call = self._toolkit_for(page="P2")
        with self.assertRaises(RuntimeError):
            call(tid)
        self.assertEqual([], tk._call.call_args_list)

    def test_r2f_no_ticket_rejected(self):
        tk, call = self._toolkit_for()
        with self.assertRaises(RuntimeError):
            call(None)
        self.assertEqual([], tk._call.call_args_list)


class IsolationCoverageTests(RemediationBase):
    def _isolate(self, page="P1"):
        identity = {"projectId": self.fake.project_id, "schematicName": "Schematic1", "pageName": page, "pcbUuid": "pcb-1"}
        tx = TransactionRecord(identity, list(SETPARAM), self.store)
        tx.persist(); tx.transition("PREFLIGHT"); tx.transition("MANUAL_REVIEW") if False else None
        tx.status = "MANUAL_REVIEW"; tx.manual_review_required = True; tx.persist()
        return tx

    def _real_toolkit(self, page="P2"):
        tk = AgentToolkit.__new__(AgentToolkit)
        tk.project_id = self.fake.project_id
        tk.schematic_name = "Schematic1"
        tk.page_name = page
        tk.page_uuid = "page-2"
        tk.pcb_uuid = "pcb-1"
        tk.trace = []
        tk.log = lambda m: None
        tk._executor = None
        # 把底层调用落到替身上（等价于编辑器写路径的替身实现）
        tk.cli = None; tk.session = "fake"
        tk._call = Mock(side_effect=lambda step, js, args=None, timeout_ms=180000: self._dispatch(step, args or {}))
        return tk

    def _dispatch(self, step, args):
        # 仅需支撑被测的直接写入方法：按 step 名分发到替身
        n = step.split("_", 1)[-1] if "_" in step else step
        if "sch_update_component" in step:
            return self.fake.sch_update_component(args.get("designator"), {})
        return {}

    def test_r3a_isolation_blocks_direct_param_write_other_page(self):
        # 先用替身 PatchExecutor 之外的 toolkit 入口：直接调 sch_update_component 应被隔离拦截
        self._isolate(page="P1")
        import lce_specguard.toolkit as _tkmod
        tk = _tkmod.AgentToolkit.__new__(_tkmod.AgentToolkit)
        tk.project_id = self.fake.project_id; tk.schematic_name = "Schematic1"; tk.page_name = "P2"
        tk.page_uuid = "page-2"; tk.pcb_uuid = "pcb-1"; tk.trace = []; tk.log = lambda m: None; tk._executor = None
        tk.store_root = self.store  # 新接口若支持则用；旧实现无此路径时写入将穿透（复现）
        tk._call = Mock(side_effect=lambda *a, **k_books: self.fake.sch_update_component("C1", {"Voltage Rating": "9V"}))
        try:
            tk.sch_update_component("C1", {"Voltage Rating": "9V"})
            blocked = False
        except RuntimeError:
            blocked = True
        self.assertTrue(blocked, "隔离状态下换页直改参数必须被拦截")
        self.assertEqual("16V", self._value())

    def test_r3b_isolation_blocks_executor_on_other_page(self):
        self._isolate(page="P1")
        fake2 = FakeToolkit(); fake2.page_name = "P2"
        ex2 = PatchExecutor(fake2, logger=lambda m: None, store_root=self.store)
        res = ex2.apply(list(SETPARAM))
        self.assertNotEqual("COMMITTED", res["status"])
        self.assertEqual(0, fake2.writes)

    def test_r3c_rollback_preserves_external_value(self):
        # 本事务写入 6.3V 后、恢复前外部改同一属性为 EXT-VAL：回滚必须保留外部值并报冲突，不得覆盖
        orig_snapshot = self.fake.sch_snapshot
        fired = {"v": False}
        def snap_then_external():
            r = orig_snapshot()
            if not fired["v"]:
                fired["v"] = True
                self.fake.components["C1"]["otherProperty"]["Voltage Rating"] = "EXT-VAL"
            return r
        self.fake.sch_snapshot = snap_then_external
        res = self.ex.apply(list(SETPARAM), rollback_after_verify=True)
        self.assertEqual("EXT-VAL", self._value())
        self.assertEqual("MANUAL_REVIEW", res["status"])


class AcceptanceEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("bm_r", ROOT / "scripts" / "benchmark_models.py")
        cls.bm = importlib.util.module_from_spec(spec); spec.loader.exec_module(cls.bm)

    def _result(self, patch):
        return {"provider": "v", "displayName": "V", "protocol": "openai", "version": "1", "status": "ok", "cases": {
            "case1_clean_mcu": {"score": {"zeroFalsePositive": True, "findingCount": 0, "pendingVerificationCount": 0}},
            "case2_injected": {"score": {"detectionRate": "4/4", "falsePositiveCount": 0, "pendingVerificationCount": 0}, "patch": patch},
            "case3_555_breathing": {"score": {"scoringTrack": "llm_full_semantic", "pointHitRate": "5/5", "coreHitRate": "1/1", "falsePositives": [], "pendingHumanCount": 0}},
        }, "datasetValidation": {"validated": True, "revision": "r"}}

    def _good_patch(self, **over):
        p = {"applied": 3, "closedLoop": True, "ercErrorCount": 0, "rollbackConsistent": True,
             "transactionStatus": "ROLLED_BACK", "transactionId": "tx-1", "executionSuccess": True,
             "ercPassed": True, "netlistReadPassed": True, "expectedChangesPassed": True,
             "rollbackVerified": True, "manualReviewRequired": False, "rollbackAfterVerify": True,
             "semanticRepairVerified": None}
        p.update(over)
        return p

    def test_r4a_manual_review_status_conflicts_closed_loop(self):
        r = self._result(self._good_patch(transactionStatus="MANUAL_REVIEW"))
        self.assertNotEqual("passed", self.bm.evaluate_acceptance(r)["state"])

    def test_r4b_rollback_unverified_conflict(self):
        r = self._result(self._good_patch(rollbackVerified=False))
        self.assertEqual("failed", self.bm.evaluate_acceptance(r)["state"])

    def test_r4c_manual_review_required_conflict(self):
        r = self._result(self._good_patch(manualReviewRequired=True))
        self.assertNotEqual("passed", self.bm.evaluate_acceptance(r)["state"])

    def test_r4d_netlist_or_expected_failed_conflict(self):
        for key in ("netlistReadPassed", "expectedChangesPassed", "ercPassed"):
            r = self._result(self._good_patch(**{key: False}))
            self.assertEqual("failed", self.bm.evaluate_acceptance(r)["state"], key)

    def test_r4e_consistent_demo_patch_passes(self):
        r = self._result(self._good_patch())
        self.assertEqual("passed", self.bm.evaluate_acceptance(r)["state"])

    def test_r4f_ordinary_commit_patch_judged_without_rollback_requirement(self):
        p = self._good_patch(transactionStatus="COMMITTED", rollbackAfterVerify=False,
                             rollbackVerified=False, rollbackConsistent=False, closedLoop=True)
        r = self._result(p)
        self.assertEqual("passed", self.bm.evaluate_acceptance(r)["state"])


class VerifyStageNetlistFailureTests(RemediationBase):
    def test_r5_netlist_fails_after_write_not_primary_preflight(self):
        # sch_read 前两次放行（预检/复核），写入后第 3 次起网表失败
        orig = self.fake.sch_read
        state = {"n": 0}
        def flaky():
            state["n"] += 1
            if state["n"] >= 3:
                self.fake.netlist_fail = True
            return orig()
        self.fake.sch_read = flaky
        res = self.ex.apply(list(SETPARAM))
        self.assertEqual(0, self.fake.pcb_import_calls)
        self.assertIn(res["status"], ("MANUAL_REVIEW", "ROLLED_BACK"))
        self.assertNotEqual("COMMITTED", res["status"])
        self.assertTrue(res["errors"])
        self.assertEqual("16V", self._value())  # 恢复动作本身已执行（回读确认失败诚实隔离）


if __name__ == "__main__":
    unittest.main()
