"""任务书 03：补丁事务故障注入与回归测试（有状态替身，非真实编辑器）。

先写三条修复前故障路径测试（F1/F2/F3），保存证据后升级执行器；
同一文件随后扩展 T01-T22。替身实现与真实 toolkit 相同的 sch_read/
sch_snapshot 数据结构，断言的是操作前后工程状态而不仅是调用次数。
"""
import copy
import json
import tempfile
import unittest
import uuid
from pathlib import Path

import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from lce_specguard.patch import PatchExecutor  # noqa: E402


class FakeToolkit:
    """有状态假编辑器。状态 = 器件属性/引脚网络/导线/标签/符号。"""

    def __init__(self):
        self.project_id = "fake-project-uuid"
        self.schematic_name = "Schematic1"
        self.page_name = "P1"
        self.page_uuid = "page-1"
        self.pcb_uuid = "pcb-1"
        self._n = 0
        def nid(p):
            self._n += 1
            return f"{p}{self._n}"
        self._nid = nid
        # 基线：U2(MCU, pin24=VDD_1 在 3V3) / R1 / C1
        self.components = {
            "U2": {"primitiveId": nid("U"), "designator": "U2", "name": "STM32",
                   "x": 100, "y": 100, "rotation": 0, "otherProperty": {"Value": "MCU", "Tolerance": "1%"},
                   "pins": [
                       {"pinNumber": "24", "pinName": "VDD_1", "x": 60, "y": 100, "side": "left", "net": "3V3"},
                       {"pinNumber": "42", "pinName": "PB6", "x": 140, "y": 100, "side": "right", "net": "I2C_SCL"},
                   ]},
            "R1": {"primitiveId": nid("U"), "designator": "R1", "name": "0603WAF", "x": 300, "y": 100, "rotation": 0,
                   "otherProperty": {"Value": "4.7k", "Voltage Rating": "50V"},
                   "pins": [
                       {"pinNumber": "1", "pinName": "1", "x": 280, "y": 100, "side": "left", "net": "3V3"},
                       {"pinNumber": "2", "pinName": "2", "x": 320, "y": 100, "side": "right", "net": "I2C_SCL"},
                   ]},
            "C1": {"primitiveId": nid("U"), "designator": "C1", "name": "CAP", "x": 300, "y": 200, "rotation": 0,
                   "otherProperty": {"Value": "10uF", "Voltage Rating": "16V"},
                   "pins": [
                       {"pinNumber": "1", "pinName": "1", "x": 280, "y": 200, "side": "left", "net": "VBUS"},
                       {"pinNumber": "2", "pinName": "2", "x": 320, "y": 200, "side": "right", "net": "GND"},
                   ]},
        }
        self.wires = [{"primitiveId": nid("W"), "net": "3V3", "line": [[60, 100], [20, 100]]},
                      {"primitiveId": nid("W"), "net": "I2C_SCL", "line": [[140, 100], [320, 100]]}]
        self.net_flags = []
        self.net_labels = []
        # 写计数与故障开关
        self.writes = 0
        self.pcb_import_calls = 0
        self.erc_mode = "ok"          # ok | raise | error | warn | empty | inconsistent
        self.netlist_fail = False
        self.barrier_fail = False
        self.fail_wire_geometries = set()   # 命中的导线几何新增/重建时抛错
        self.merge_wires = False             # 模拟编辑器合并导线时换 ID
        self.id_churn_on_read = False
        self._external_on_first_write = None
        self._external_before_second_read = None
        self.sch_read_calls = 0
        self.fail_restore_to = None   # sch_update 恢复到该值时抛错
        self.on_remove = None         # sch_remove 时执行的外部干扰钩子

    # ---------- 工具 ----------
    def _churn_ids(self):
        for c in self.components.values():
            c["primitiveId"] = self._nid("U")
        for w in self.wires:
            w["primitiveId"] = self._nid("W")
        for f in self.net_flags:
            f["primitiveId"] = self._nid("F")
        for a in self.net_labels:
            a["primitiveId"] = self._nid("A")

    def add_external_component(self, des="UEXT"):
        self._n += 1
        self.components[des] = {"primitiveId": self._nid("U"), "designator": des, "name": "EXT",
                                "x": 900, "y": 900, "rotation": 0, "otherProperty": {"Value": "EXT"},
                                "pins": [{"pinNumber": "1", "pinName": "1", "x": 880, "y": 900, "side": "left", "net": None}]}

    def _maybe_external(self):
        if self._external_on_first_write:
            fn, self._external_on_first_write = self._external_on_first_write, None
            fn()

    # ---------- 读取 ----------
    def sch_read(self):
        self.sch_read_calls += 1
        if self._external_before_second_read and self.sch_read_calls >= 2:
            fn, self._external_before_second_read = self._external_before_second_read, None
            fn()
        if self.id_churn_on_read:
            self._churn_ids()
        rows, nets = [], {}
        for des, comp in self.components.items():
            for p in comp["pins"]:
                rows.append({"designator": des, "pinNumber": p["pinNumber"], "pinName": p["pinName"], "net": p.get("net")})
                if p.get("net"):
                    nets.setdefault(p["net"], []).append({"designator": des, "pinNumber": p["pinNumber"], "pinName": p["pinName"]})
        netlist = {"error": "injected netlist failure"} if self.netlist_fail else {"rows": rows, "nets": nets, "componentCount": len(self.components)}
        return {
            "identity": {"projectId": self.project_id, "schematicName": self.schematic_name, "pageName": self.page_name},
            "components": [{"primitiveId": c["primitiveId"], "designator": d, "componentName": c["name"],
                            "x": c["x"], "y": c["y"], "rotation": c["rotation"], "value": c["otherProperty"].get("Value"),
                            "otherProperty": copy.deepcopy(c["otherProperty"]),
                            "pins": [{k: p.get(k) for k in ("pinNumber", "pinName", "x", "y", "side")} for p in c["pins"]]}
                           for d, c in self.components.items()],
            "netFlags": copy.deepcopy(self.net_flags),
            "wires": copy.deepcopy(self.wires),
            "netLabels": copy.deepcopy(self.net_labels),
            "netlist": netlist,
        }

    def sch_snapshot(self):
        return {
            "components": [{"id": c["primitiveId"], "designator": d} for d, c in self.components.items()],
            "netFlags": [{"id": f["primitiveId"], "name": f.get("name", "")} for f in self.net_flags],
            "wires": [{"id": w["primitiveId"], "net": w["net"], "line": copy.deepcopy(w["line"])} for w in self.wires],
            "attributes": [{"id": a["primitiveId"], "key": "Net", "value": a.get("value", "")} for a in self.net_labels],
        }

    def barriers(self):
        if self.barrier_fail:
            raise RuntimeError("injected barrier timeout")
        return {"barriers": {"persist": "ok", "docs": "ok"}}

    def erc_check(self):
        if self.erc_mode == "raise":
            raise RuntimeError("injected ERC exception")
        if self.erc_mode == "empty":
            return {}
        if self.erc_mode == "error":
            v = [{"type": "error", "rule": "X", "primitives": []}]
            return {"gatePassed": False, "totalCount": 1, "byType": {"error": 1}, "violations": v}
        if self.erc_mode == "warn":
            v = [{"type": "warn", "rule": "FLOAT", "primitives": []}]
            return {"gatePassed": False, "totalCount": 1, "byType": {"warn": 1}, "violations": v}
        if self.erc_mode == "inconsistent":
            return {"gatePassed": True, "totalCount": 5, "byType": {}, "violations": []}
        return {"gatePassed": True, "totalCount": 0, "byType": {}, "violations": []}

    def _find_component(self, des):
        if des not in self.components:
            raise RuntimeError(f"找不到器件 {des}")
        c = self.components[des]
        return {"primitiveId": c["primitiveId"], "designator": des, "value": c["otherProperty"].get("Value")}

    def resolve_pin_anchor(self, at):
        des, _, token = str(at).partition(".")
        comp = self.components.get(des)
        if not comp:
            raise RuntimeError(f"找不到器件 {des}")
        for p in comp["pins"]:
            if str(p["pinNumber"]) == token or p["pinName"] == token:
                return {"designator": des, "pinNumber": p["pinNumber"], "pinName": p["pinName"],
                        "x": p["x"], "y": p["y"], "side": p["side"], "net": p.get("net")}
        raise RuntimeError(f"{des} 无引脚 {token}")

    def lib_search(self, keyword, items=5):
        return [{"name": keyword, "uuid": "lib-" + str(keyword)}] if keyword else []

    # ---------- 写入 ----------
    def sch_update_component(self, des, props):
        self._maybe_external()
        comp = self.components[des]
        if self.fail_restore_to and any(str(v) == str(self.fail_restore_to) and str(comp["otherProperty"].get(k)) != str(v) for k, v in props.items()):
            raise RuntimeError("injected prop restore failure")
        before = {k: comp["otherProperty"][k] for k in props if k in comp["otherProperty"]}
        for k, v in props.items():
            if v is None:
                comp["otherProperty"].pop(k, None)
            else:
                comp["otherProperty"][k] = v
        self.writes += 1
        after = {k: comp["otherProperty"][k] for k in props if k in comp["otherProperty"]}
        return {"before": before, "after": after, "primitiveId": comp["primitiveId"]}

    def _set_net_at(self, x, y, net):
        for comp in self.components.values():
            for p in comp["pins"]:
                if p["x"] == x and p["y"] == y and net:
                    p["net"] = net

    def sch_add_wire(self, line, net=""):
        self._maybe_external()
        key = json.dumps(line, sort_keys=True)
        if key in self.fail_wire_geometries:
            raise RuntimeError("injected wire failure")
        wid = self._nid("W")
        self.wires.append({"primitiveId": wid, "net": net, "line": copy.deepcopy(line)})
        for pt in line:
            self._set_net_at(pt[0], pt[1], net)
        if self.merge_wires and self.wires:
            # 模拟编辑器合并：原始导线被新导线吸收并消失（回滚需重建）
            self.wires.pop(0)
        self.writes += 1
        return {"primitiveId": wid, "net": net}

    def sch_add_component(self, keyword=None, x=0, y=0, designator=None, properties=None, rotation=0):
        self._maybe_external()
        des = designator or f"R{len(self.components)+10}"
        if rotation == 90:
            pins = [{"pinNumber": "1", "pinName": "1", "x": x, "y": y - 20, "side": "top", "net": None},
                    {"pinNumber": "2", "pinName": "2", "x": x, "y": y + 20, "side": "bottom", "net": None}]
        else:
            pins = [{"pinNumber": "1", "pinName": "1", "x": x - 20, "y": y, "side": "left", "net": None},
                    {"pinNumber": "2", "pinName": "2", "x": x + 20, "y": y, "side": "right", "net": None}]
        props = dict(properties or {})
        pid = self._nid("U")
        self.components[des] = {"primitiveId": pid, "designator": des, "name": keyword, "x": x, "y": y,
                                "rotation": rotation, "otherProperty": props, "pins": pins}
        self.writes += 1
        return {"primitiveId": pid, "designator": des, "pins": copy.deepcopy(pins)}

    def sch_add_net_label(self, net, x, y, rotation=0):
        self._maybe_external()
        a = {"primitiveId": self._nid("A"), "key": "Net", "value": net, "x": x, "y": y}
        self.net_labels.append(a)
        self.writes += 1
        return {"primitiveId": a["primitiveId"], "net": net}

    def sch_add_net_flag(self, net, x, y, flag_type="Power", rotation=0):
        self._maybe_external()
        f = {"primitiveId": self._nid("F"), "name": net, "type": flag_type, "x": x, "y": y, "rotation": rotation}
        self.net_flags.append(f)
        self.writes += 1
        return {"primitiveId": f["primitiveId"], "net": net}

    def sch_remove(self, component_id=None, component_ids=None, wire_ids=None,
                   net_label_ids=None, net_flag_ids=None, with_wires=True):
        self._maybe_external()
        if self.on_remove:
            self.on_remove()
        for pid in (component_ids or []) + ([component_id] if component_id else []):
            for des in [d for d, c in self.components.items() if c["primitiveId"] == pid]:
                del self.components[des]
            self.writes += 1
        for wid in wire_ids or []:
            self.wires = [w for w in self.wires if w["primitiveId"] != wid]
            self.writes += 1
        for aid in net_label_ids or []:
            self.net_labels = [a for a in self.net_labels if a["primitiveId"] != aid]
            self.writes += 1
        for fid in net_flag_ids or []:
            self.net_flags = [f for f in self.net_flags if f["primitiveId"] != fid]
            self.writes += 1
        return {"ok": True}

    def pcb_import_changes(self, verified_by_transaction=None):
        self.pcb_import_calls += 1
        self.last_pcb_token = verified_by_transaction
        return {"ok": True}


def make_executor(fake=None, tmp=None):
    fake = fake or FakeToolkit()
    # 测试事务必须写入独立临时库；缺省 None 会让旧兼容分支落到生产
    # logs/transactions，制造带 fake-project-uuid 的测试记录（2026-12-14 发现）。
    tmp = tmp or tempfile.mkdtemp(prefix="lce-tx-prefix-")
    kwargs = {}
    try:
        ex = PatchExecutor(fake, logger=lambda m: None, store_root=tmp)  # 新接口
    except TypeError:
        ex = PatchExecutor(fake, logger=lambda m: None)
    return fake, ex


SETPARAM = [{"op": "set_param", "designator": "C1", "properties": {"Voltage Rating": "6.3V"}}]


class FaultInjectionPrefixTests(unittest.TestCase):
    """修复前三条故障路径（F1/F2/F3）——升级后应全部转绿。"""

    def test_f1_erc_exception_must_not_leave_residue(self):
        fake, ex = make_executor()
        fake.erc_mode = "raise"
        try:
            res = ex.apply(list(SETPARAM), rollback_after_verify=True)
            status = res.get("status")
        except Exception:
            status = "raised"
        # 正确语义：参数恢复 16V（未残留 6.3V），且结果不得是成功提交
        self.assertEqual("16V", fake.components["C1"]["otherProperty"]["Voltage Rating"])
        self.assertNotEqual("COMMITTED", status)

    def test_f2_erc_failure_must_not_import_pcb(self):
        fake, ex = make_executor()
        fake.erc_mode = "error"
        try:
            ex.apply(list(SETPARAM))  # 非演示模式：旧代码在此仍会导入 PCB
        except Exception:
            pass
        self.assertEqual(0, fake.pcb_import_calls)

    def test_f3_wire_recreate_failure_must_not_claim_rolled_back(self):
        fake, ex = make_executor()
        fake.merge_wires = True
        # 新增导线触发编辑器合并：原始导线 [60,100]->[20,100] 消失，回滚需重建；注入重建失败
        fake.fail_wire_geometries = {json.dumps([[60, 100], [20, 100]], sort_keys=True)}
        ops = list(SETPARAM) + [{"op": "add_wire", "line": [[140, 100], [180, 100]], "net": "I2C_SCL"}]
        try:
            res = ex.apply(ops, rollback_after_verify=True)
            claim = res.get("status")
            rb_ok = bool((res.get("rollback") or {}).get("verified"))
        except Exception:
            claim, rb_ok = "raised", False
        self.assertFalse(rb_ok and claim not in ("MANUAL_REVIEW", "raised"))
        self.assertIn(claim, ("MANUAL_REVIEW", "raised", "REJECTED"))


class TransactionRegressionTests(unittest.TestCase):
    """T01-T22（任务书 03 §七）。每例用独立临时事务库与全新替身状态。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Path(self._tmp.name) / "transactions"
        self.fake = FakeToolkit()
        self.ex = PatchExecutor(self.fake, logger=lambda m: None, store_root=self.store)

    def tearDown(self):
        self._tmp.cleanup()

    def _value(self, des="C1", key="Voltage Rating"):
        return self.fake.components[des]["otherProperty"].get(key)

    # T01 正常参数修改并提交
    def test_t01_normal_param_commit(self):
        res = self.ex.apply(list(SETPARAM))
        self.assertEqual("COMMITTED", res["status"])
        self.assertEqual("6.3V", self._value())
        self.assertTrue(res["verification"]["ercPassed"])
        self.assertTrue(res["verification"]["netlistReadPassed"])
        self.assertTrue(res["verification"]["expectedChangesPassed"])
        self.assertIsNone(res["verification"]["semanticRepairVerified"])
        # 任务书03A：普通提交只写原理图，PCB 同步须显式请求，导入调用必须为 0
        self.assertEqual(0, self.fake.pcb_import_calls)
        self.assertFalse(res["pcb"]["requested"])
        self.assertTrue((self.store / res["transactionId"] / "transaction.json").exists())

    # T02 整批预检最后一项非法 -> 零写入
    def test_t02_preflight_last_invalid_zero_writes(self):
        ops = list(SETPARAM) + [{"op": "set_param", "designator": "NOPE", "properties": {"Value": "1k"}}]
        res = self.ex.apply(ops)
        self.assertEqual("REJECTED", res["status"])
        self.assertEqual(0, self.fake.writes)
        self.assertEqual("16V", self._value())

    # T03 第二条执行失败 -> 第一条恢复
    def test_t03_second_op_fails_first_restored(self):
        bad = [[500, 500], [540, 500]]
        self.fake.fail_wire_geometries = {json.dumps(bad, sort_keys=True)}
        ops = list(SETPARAM) + [{"op": "add_wire", "line": bad, "net": "GND"}]
        res = self.ex.apply(ops, rollback_after_verify=True)
        self.assertEqual("ROLLED_BACK", res["status"])
        self.assertEqual("16V", self._value())
        self.assertEqual(0, self.fake.pcb_import_calls)

    # T04 ERC 抛异常 -> 恢复且保留原始错误
    def test_t04_erc_exception_rolls_back_with_original_error(self):
        self.fake.erc_mode = "raise"
        res = self.ex.apply(list(SETPARAM), rollback_after_verify=True)
        self.assertEqual("ROLLED_BACK", res["status"])
        self.assertEqual("16V", self._value())
        self.assertTrue(res["errors"])
        self.assertFalse(res["manualReviewRequired"])

    # T05 ERC 返回 error -> 不导入 PCB 并回滚
    def test_t05_erc_error_no_pcb_rollback(self):
        self.fake.erc_mode = "error"
        res = self.ex.apply(list(SETPARAM))
        self.assertEqual("ROLLED_BACK", res["status"])
        self.assertEqual(0, self.fake.pcb_import_calls)
        self.assertEqual("16V", self._value())

    # T06 ERC 仅 warning -> 记录警告并继续
    def test_t06_warn_only_continues(self):
        self.fake.erc_mode = "warn"
        res = self.ex.apply(list(SETPARAM))
        self.assertEqual("COMMITTED", res["status"])
        self.assertEqual(1, res["verification"]["erc"]["warningCount"])

    # T07 ERC 空响应 -> 禁止提交
    def test_t07_erc_empty_response_no_commit(self):
        self.fake.erc_mode = "empty"
        res = self.ex.apply(list(SETPARAM))
        self.assertEqual("ROLLED_BACK", res["status"])
        self.assertEqual(0, self.fake.pcb_import_calls)
        self.assertEqual("16V", self._value())

    # T08 写入后屏障超时 -> 恢复或隔离（二选一明确终态）
    def test_t08_barrier_timeout_recovers_or_isolates(self):
        self.fake.barrier_fail = True
        res = self.ex.apply(list(SETPARAM), rollback_after_verify=True)
        self.assertIn(res["status"], ("ROLLED_BACK", "MANUAL_REVIEW"))
        self.assertEqual(0, self.fake.pcb_import_calls)
        self.assertTrue(res["errors"])

    # T09 网表回读失败 -> 禁止提交
    def test_t09_netlist_read_failure_rejected(self):
        self.fake.netlist_fail = True
        res = self.ex.apply(list(SETPARAM))
        self.assertEqual("REJECTED", res["status"])
        self.assertEqual(0, self.fake.writes)
        self.assertEqual(0, self.fake.pcb_import_calls)

    # T10 导线重建失败 -> MANUAL_REVIEW
    def test_t10_wire_recreate_failure_manual_review(self):
        self.fake.merge_wires = True
        self.fake.fail_wire_geometries = {json.dumps([[60, 100], [20, 100]], sort_keys=True)}
        ops = list(SETPARAM) + [{"op": "add_wire", "line": [[140, 100], [180, 100]], "net": "I2C_SCL"}]
        res = self.ex.apply(ops, rollback_after_verify=True)
        self.assertEqual("MANUAL_REVIEW", res["status"])
        self.assertTrue(res["manualReviewRequired"])
        self.assertFalse(res["rollback"]["verified"])

    # T11 属性恢复失败 -> MANUAL_REVIEW
    def test_t11_prop_restore_failure_manual_review(self):
        self.fake.fail_restore_to = "16V"
        res = self.ex.apply(list(SETPARAM), rollback_after_verify=True)
        self.assertEqual("MANUAL_REVIEW", res["status"])
        self.assertEqual("6.3V", self._value())

    # T12 回滚后网络变化 -> 不得标记恢复成功
    def test_t12_network_changed_after_rollback_not_success(self):
        self.fake.on_remove = lambda: self.fake.components["U2"]["pins"][0].update({"net": "VBUS"})
        ops = list(SETPARAM) + [{"op": "add_wire", "line": [[500, 500], [540, 500]], "net": "GND"}]
        res = self.ex.apply(ops, rollback_after_verify=True)
        self.assertNotEqual("ROLLED_BACK", res["status"])
        self.assertEqual("MANUAL_REVIEW", res["status"])
        kinds = [d.get("kind") for d in res["rollback"]["differences"]]
        self.assertIn("pin_net_changed", kinds)

    # T13 图元 ID 变化但语义一致 -> 区分报告且判一致
    def test_t13_id_churn_but_consistent(self):
        self.fake.id_churn_on_read = True
        res = self.ex.apply(list(SETPARAM), rollback_after_verify=True)
        self.assertEqual("ROLLED_BACK", res["status"])
        self.assertTrue(res["rollback"]["consistent"])
        self.assertTrue(res["rollback"]["identityChanges"])

    # T14 演示回滚模式 PCB 导入为零
    def test_t14_demo_rollback_no_pcb(self):
        res = self.ex.apply(list(SETPARAM), rollback_after_verify=True)
        self.assertEqual("ROLLED_BACK", res["status"])
        self.assertEqual(0, self.fake.pcb_import_calls)
        self.assertFalse(res["pcb"]["imported"])

    # T15 dry_run 零写入
    def test_t15_dry_run_zero_writes(self):
        res = self.ex.apply(list(SETPARAM), dry_run=True)
        self.assertEqual(0, self.fake.writes)
        self.assertEqual(0, self.fake.pcb_import_calls)
        self.assertNotEqual("COMMITTED", res["status"])
        self.assertTrue(res.get("dryRun"))

    # T16 同一执行器连续两次状态独立
    def test_t16_sequential_transactions_independent(self):
        r1 = self.ex.apply(list(SETPARAM), rollback_after_verify=True)
        r2 = self.ex.apply([{"op": "set_param", "designator": "C1", "properties": {"Value": "22uF"}}], rollback_after_verify=True)
        self.assertNotEqual(r1["transactionId"], r2["transactionId"])
        self.assertEqual("ROLLED_BACK", r1["status"])
        self.assertEqual("ROLLED_BACK", r2["status"])
        self.assertEqual("16V", self._value())
        # 第二次事务独立恢复自己的原值（不继承第一次事务的临时状态）
        self.assertEqual("10uF", self.fake.components["C1"]["otherProperty"].get("Value"))

    # T17 写入前外部修改 -> 拒绝
    def test_t17_external_change_before_write_rejected(self):
        self.fake._external_before_second_read = self.fake.add_external_component
        res = self.ex.apply(list(SETPARAM))
        self.assertEqual("REJECTED", res["status"])
        self.assertEqual(0, self.fake.writes)

    # T18 事务中途外部新增器件不被误删（但诚实标记 MANUAL_REVIEW）
    def test_t18_external_component_not_deleted(self):
        self.fake._external_on_first_write = self.fake.add_external_component
        res = self.ex.apply(list(SETPARAM), rollback_after_verify=True)
        self.assertIn("UEXT", self.fake.components)
        self.assertEqual("MANUAL_REVIEW", res["status"])
        self.assertEqual("16V", self._value())

    # T19 模拟进程异常终止 -> 下次操作识别未完成事务并阻止；解除隔离需有记录
    def test_t19_interrupted_transaction_blocks_and_resolution(self):
        from lce_specguard.transaction import TransactionRecord, resolve_isolation
        identity = {"projectId": self.fake.project_id, "schematicName": self.fake.schematic_name, "pageName": self.fake.page_name}
        crashed = TransactionRecord(identity, list(SETPARAM), self.store)
        crashed.persist()
        crashed.transition("PREFLIGHT")  # 停留在非终结状态 = 进程死亡现场
        res = self.ex.apply(list(SETPARAM))
        self.assertNotEqual("COMMITTED", res["status"])
        self.assertTrue(res["manualReviewRequired"])
        self.assertEqual(0, self.fake.writes)
        resolve_isolation(self.store, crashed.transaction_id, "人工回读确认工程无损", resolved_by="test")
        res2 = self.ex.apply(list(SETPARAM), rollback_after_verify=True)
        self.assertEqual("ROLLED_BACK", res2["status"])

    # T20 历史报告缺验证字段 -> 不授予质量通过
    def test_t20_old_record_missing_fields_not_passed(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("bm_t20", Path(__file__).resolve().parents[1] / "scripts" / "benchmark_models.py")
        bm = importlib.util.module_from_spec(spec); spec.loader.exec_module(bm)
        old = {"provider": "v", "displayName": "V", "protocol": "openai", "version": "1", "status": "ok", "cases": {
            "case1_clean_mcu": {"score": {"zeroFalsePositive": True, "findingCount": 0}},
            "case2_injected": {"score": {"detectionRate": "4/4", "falsePositiveCount": 0},
                               "patch": {"applied": 3, "closedLoop": True, "ercErrorCount": 0, "rollbackConsistent": True}},
            "case3_555_breathing": {"score": {"scoringTrack": "llm_full_semantic", "pointHitRate": "5/5", "coreHitRate": "1/1", "falsePositives": []}},
        }, "datasetValidation": {"validated": True, "revision": "x"}}
        self.assertNotEqual("passed", bm.evaluate_acceptance(old)["state"])

    # T21 同属性连续修改两次 -> 回滚到最初原值
    def test_t21_same_prop_twice_restores_first_original(self):
        ops = [{"op": "set_param", "designator": "C1", "properties": {"Voltage Rating": "6.3V"}},
               {"op": "set_param", "designator": "C1", "properties": {"Voltage Rating": "10V"}}]
        res = self.ex.apply(ops, rollback_after_verify=True)
        self.assertEqual("ROLLED_BACK", res["status"])
        self.assertEqual("16V", self._value())

    # T22 原本不存在的属性：演示模式预检拒绝（真实 API 无法删除，04-A4 实测）；普通提交允许新增
    def test_t22_absent_property_demo_rejected_ordinary_allowed(self):
        ops = [{"op": "set_param", "designator": "C1", "properties": {"BrandNewProp": "X"}}]
        res = self.ex.apply(ops, rollback_after_verify=True)
        self.assertEqual("REJECTED", res["status"])
        self.assertEqual(0, self.fake.writes)
        self.assertNotIn("BrandNewProp", self.fake.components["C1"]["otherProperty"])
        res2 = self.ex.apply(ops)  # 普通提交无回滚义务，可新增
        self.assertEqual("COMMITTED", res2["status"])
        self.assertEqual("X", self.fake.components["C1"]["otherProperty"].get("BrandNewProp"))


if __name__ == "__main__":
    unittest.main()
