"""任务书04阶段A：语义验证器矩阵 + 事务集成（合成上下文与有状态替身）。"""
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
_spec = importlib.util.spec_from_file_location("tx_base4", ROOT / "tests" / "test_patch_transactions.py")
_base = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(_base)
FakeToolkit = _base.FakeToolkit

from lce_specguard.patch import PatchExecutor  # noqa: E402
from lce_specguard.semantic_verification import verify_semantic_targets, verify_target  # noqa: E402

IDENT = {"projectId": "p1", "schematicName": "Schematic1", "pageName": "P1"}


def C(des, name, props, pins, fp="R0603"):
    return {"designator": des, "componentName": name, "footprint": fp,
            "otherProperty": props,
            "pins": [{"pinNumber": n, "pinName": pn, "net": net, "x": x, "y": 100, "side": "left"}
                     for (n, pn, net, x) in pins]}


def read(comps):
    rows = []
    for c in comps:
        for p in c["pins"]:
            rows.append({"designator": c["designator"], "pinNumber": p["pinNumber"],
                         "pinName": p["pinName"], "net": p.get("net")})
    return {"components": comps, "netlist": {"rows": rows, "nets": {}}}


MCU = lambda nets: C("U2", "STM32", {}, [("24", "VDD_1", nets.get("vdd"), 60), ("42", "PB6", nets.get("scl"), 140)])
SENSOR = C("U3", "BME280", {}, [("4", "SCK", "I2C_SCL", 200)], fp="LGA-8")


def pullup_ctx(res_net_other="3V3", value="4.7k", fp="R0603", present=True, name="RES", desc=None):
    comps = [MCU({"vdd": "3V3", "scl": "I2C_SCL"}), SENSOR]
    if present:
        props = {"Value": value}
        if desc:
            props["Description"] = desc
        comps.append(C("R9", name, props, [("1", "1", res_net_other, 300), ("2", "2", "I2C_SCL", 340)], fp=fp))
    return read(comps)


class PullupTests(unittest.TestCase):
    T = {"targetId": "t1", "category": "missing_pullup", "net": "I2C_SCL", "supplyNet": "3V3"}

    def test_correct_pullup_passes(self):
        r = verify_target(self.T, pullup_ctx(present=False), pullup_ctx(), IDENT)
        self.assertEqual("passed", r["status"])
        self.assertTrue(r["preconditionVerified"] and r["postconditionVerified"])

    def test_grounded_wrong_supply_wrong_value_wrong_type_dangling_fail(self):
        before = pullup_ctx(present=False)
        for after, why in [
            (pullup_ctx(res_net_other="GND"), "grounded"),
            (pullup_ctx(res_net_other="VBUS"), "wrong supply domain"),
            (pullup_ctx(value="100k"), "wrong value"),
            (pullup_ctx(fp="C0603", value="100nF"), "capacitor not resistor"),
        ]:
            r = verify_target(self.T, before, after, IDENT)
            self.assertEqual("failed", r["status"], why)
        dang = read([MCU({"vdd": "3V3", "scl": "I2C_SCL"}), SENSOR,
                     C("R9", "RES", {"Value": "4.7k"}, [("1", "1", None, 300), ("2", "2", "I2C_SCL", 340)])])
        self.assertEqual("failed", verify_target(self.T, before, dang, IDENT)["status"])

    def test_preexisting_pullup_precondition_false(self):
        r = verify_target(self.T, pullup_ctx(), pullup_ctx(), IDENT)
        self.assertEqual("failed", r["status"])
        self.assertFalse(r["preconditionVerified"])
        self.assertTrue(r["postconditionVerified"])

    def test_value_part_identity_conflict_fails(self):
        # 05A 反例：Value 写 4.7k，但实际料号/描述是 5.1k（0603WAF5101T5E）。
        T = dict(self.T, expectedPartKeyword="0603WAF4701T5E", expectedValue="4.7k")
        before = pullup_ctx(present=False)
        liar = pullup_ctx(value="4.7k", name="0603WAF5101T5E", desc="厚膜电阻 5.1kΩ ±1%")
        r = verify_target(T, before, liar, IDENT)
        self.assertEqual("failed", r["status"])
        self.assertFalse(r["postconditionVerified"])
        self.assertTrue(any("冲突" in u for u in r["unresolved"]))

    def test_matching_r4_part_passes(self):
        T = dict(self.T, expectedPartKeyword="0603WAF4701T5E", expectedValue="4.7k")
        before = pullup_ctx(present=False)
        good = pullup_ctx(value="4.7k", name="0603WAF4701T5E", desc="厚膜电阻 4.7kΩ ±1%")
        r = verify_target(T, before, good, IDENT)
        self.assertEqual("passed", r["status"])


class DecouplingTests(unittest.TestCase):
    T = {"targetId": "t2", "category": "missing_decoupling", "net": "3V3"}

    def _ctx(self, cap=None):
        comps = [MCU({"vdd": "3V3", "scl": "I2C_SCL"}), SENSOR]
        if cap:
            comps.append(cap)
        return read(comps)

    def test_correct_and_unit_equivalent_pass(self):
        before = self._ctx()
        for val in ("100nF", "0.1uF", "100000pF", "1uF", "10nF"):
            cap = C("C9", "CAP", {"Value": val}, [("1", "1", "3V3", 300), ("2", "2", "GND", 340)], fp="C0603")
            r = verify_target(self.T, before, self._ctx(cap), IDENT)
            self.assertEqual("passed", r["status"], val)

    def test_wrong_net_type_out_of_range_fail(self):
        before = self._ctx()
        bads = [
            C("C9", "CAP", {"Value": "100nF"}, [("1", "1", "VBUS", 300), ("2", "2", "GND", 340)], fp="C0603"),
            C("R9", "RES", {"Value": "100"}, [("1", "1", "3V3", 300), ("2", "2", "GND", 340)], fp="R0603"),
            C("C9", "CAP", {"Value": "10uF"}, [("1", "1", "3V3", 300), ("2", "2", "GND", 340)], fp="C0603"),
        ]
        for cap in bads:
            self.assertEqual("failed", verify_target(self.T, before, self._ctx(cap), IDENT)["status"])


def rating_ctx(part, rating_prop, desc=None):
    props = {"Value": "10uF", "Voltage Rating": rating_prop, "Manufacturer Part": part}
    if desc:
        props["Description"] = desc
    return read([C("C1", "CAP-" + part, props, [("1", "1", "VBUS", 300), ("2", "2", "GND", 340)], fp="C0603")])


class RatingTests(unittest.TestCase):
    T = {"targetId": "t3", "category": "insufficient_voltage_derating", "designator": "C1", "net": "VBUS", "thresholdV": 7.5}

    def test_property_only_change_fails(self):
        before = rating_ctx("OLD6V", "6.3V")
        after = rating_ctx("OLD6V", "16V")
        r = verify_target(self.T, before, after, IDENT)
        self.assertEqual("failed", r["status"])
        self.assertTrue(r["preconditionVerified"])

    def _tbl(self, part, rated):
        return [{"manufacturer": "ACME", "manufacturerPart": part, "ratedVoltageV": rated,
                 "sourceSha256": "a" * 64, "source": "local manual p.1"}]

    def test_reliable_new_part_passes_and_boundary(self):
        before = rating_ctx("OLD6V", "6.3V")
        after = rating_ctx("NEW16V", "16V", desc="10uF 额定电压:16V X7R")
        self.assertEqual("passed", verify_target(self.T, before, after, IDENT, trusted_evidence_table=self._tbl("NEW16V", 16))["status"])
        edge = rating_ctx("NEW75", "7.5V", desc="额定电压:7.5V")
        self.assertEqual("passed", verify_target(self.T, before, edge, IDENT, trusted_evidence_table=self._tbl("NEW75", 7.5))["status"])
        liar = rating_ctx("NEWY", "16V", desc="额定电压:6.3V")
        self.assertEqual("failed", verify_target(self.T, before, liar, IDENT, trusted_evidence_table=self._tbl("NEWY", 6.3))["status"])
        contra = rating_ctx("NEWZ", "16V")
        self.assertEqual("failed", verify_target(self.T, before, contra, IDENT, trusted_evidence_table=self._tbl("NEWZ", 25))["status"])

    def test_missing_manufacturer_evidence_unknown_and_mismatch_fails(self):
        before = rating_ctx("OLD6V", "6.3V")
        unknown = rating_ctx("NEWX", "16V")  # 有新型号但无制造商额定依据
        self.assertEqual("unknown", verify_target(self.T, before, unknown, IDENT)["status"])
        liar = rating_ctx("NEWY", "16V", desc="额定电压:6.3V")  # 无证据表：自填描述不算制造商证据
        self.assertEqual("unknown", verify_target(self.T, before, liar, IDENT)["status"])


def cross_ctx(net_u2="OV_5V_OUT", net_u4="OV_5V_OUT", extra=()):
    comps = [C("U4", "74HC04", {}, [("2", "1Y", net_u4, 300), ("14", "VCC", "VBUS", 340)], fp="SOIC-14"),
             C("U2", "STM32", {}, [("14", "PA4", net_u2, 100)], fp="LQFP-48")]
    comps.extend(extra)
    return read(comps)


class CrossVoltageTests(unittest.TestCase):
    T = {"targetId": "t4", "category": "over_voltage_direct_drive", "net": "OV_5V_OUT",
         "source": {"designator": "U4", "pinNumber": "2"}, "target": {"designator": "U2", "pinNumber": "14"}}

    def test_still_direct_fails_and_rename_only_fails_and_disconnect_fails(self):
        before = cross_ctx()
        self.assertEqual("failed", verify_target(self.T, before, cross_ctx(), IDENT)["status"])
        renamed = cross_ctx(net_u2="SIG_X", net_u4="SIG_X")
        self.assertEqual("failed", verify_target(self.T, before, renamed, IDENT)["status"])
        disc = cross_ctx(net_u2=None)
        self.assertEqual("failed", verify_target(self.T, before, disc, IDENT)["status"])

    def test_bounds_evidence_safe_direct_is_not_a_repair_and_divider_unsupported(self):
        before = cross_ctx()
        safe = dict(self.T, sourceVoltageMax=3.3, targetInputMaxV=5.0)
        self.assertNotEqual("passed", verify_target(safe, before, cross_ctx(), IDENT)["status"])
        bev = {"source": {"voltageMax": 3.3, "sha256": "b" * 64}, "target": {"voltageMax": 5.0, "sha256": "c" * 64}}
        r_safe = verify_target(dict(self.T, boundsEvidence=bev), before, cross_ctx(), IDENT)
        # 04B：bounds 声明不可信一律忽略；仍直连 -> failed，前置直连证据成立
        self.assertEqual("failed", r_safe["status"])
        self.assertTrue(r_safe["preconditionVerified"])
        div = cross_ctx(net_u4="SRC5", net_u2="TGT3", extra=[
            C("R8", "RES", {"Value": "10k"}, [("1", "1", "SRC5", 400), ("2", "2", "TGT3", 440)])])
        r = verify_target(self.T, before, div, IDENT)
        self.assertEqual("unsupported", r["status"])


class TxIntegrationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = Path(self._tmp.name) / "transactions"
        self.fake = FakeToolkit()
        self.ex = PatchExecutor(self.fake, logger=lambda m: None, store_root=self.store)

    def tearDown(self):
        self._tmp.cleanup()

    def test_demo_semantic_evidence_preserved_before_rollback(self):
        ops = [{"op": "add_decoupling", "at": "U2.VDD_1", "to": "GND", "value": "100nF", "designator": "C91"}]
        targets = [{"targetId": "probe-dec", "category": "missing_decoupling", "net": "3V3"}]
        res = self.ex.apply(ops, rollback_after_verify=True, semantic_targets=targets)
        self.assertEqual("ROLLED_BACK", res["status"])
        self.assertIs(res["verification"]["semanticRepairVerified"], True)
        self.assertNotIn("C91", self.fake.components)  # 当前工程已恢复
        # 证据文件保留修改生效时的语义结果
        ver = (Path(res["transactionDir"]) / "verification.json").read_text(encoding="utf-8")
        self.assertIn("preconditionVerified", ver)

    def test_semantic_failure_rolls_back_without_rollback_mode(self):
        ops = [{"op": "set_param", "designator": "C1", "properties": {"Voltage Rating": "6.3V"}}]
        targets = [{"targetId": "dec", "category": "missing_decoupling", "net": "3V3"}]
        res = self.ex.apply(ops, semantic_targets=targets)
        self.assertEqual("ROLLED_BACK", res["status"])
        self.assertIs(res["verification"]["semanticRepairVerified"], False)
        self.assertEqual(0, self.fake.pcb_import_calls)

    def test_unreplaced_part_semantic_blocks_commit(self):
        # 第一步把基线改成真不足 6.3V；第二步只改型号字符串/电压属性、器件库身份未变 -> failed 阻断提交
        self.ex.apply([{"op": "set_param", "designator": "C1", "properties": {"Voltage Rating": "6.3V"}}])
        ops = [{"op": "set_param", "designator": "C1", "properties": {"Manufacturer Part": "NEWX", "Voltage Rating": "16V"}}]
        targets = [{"targetId": "rat", "category": "insufficient_voltage_derating", "designator": "C1", "thresholdV": 7.5}]
        res = self.ex.apply(ops, semantic_targets=targets)
        self.assertEqual("ROLLED_BACK", res["status"])
        self.assertIs(res["verification"]["semanticRepairVerified"], False)
        tgt = res["verification"]["semanticVerification"]["targets"][0]
        self.assertEqual("failed", tgt["status"])

    def test_not_requested_and_empty_targets_never_pass(self):
        r1 = self.ex.apply(list(_base.SETPARAM))
        self.assertIsNone(r1["verification"]["semanticRepairVerified"])
        self.assertFalse(r1["verification"]["semanticVerification"]["requested"])
        whole = verify_semantic_targets([], {}, {}, IDENT)
        self.assertIsNone(whole["passed"])


class LoadProtectionReproTests(unittest.TestCase):
    """04A §1：删掉目标负载仍判修复通过（修复前复现）。"""

    def test_deleted_load_with_pullup_present_must_not_pass(self):
        before = pullup_ctx(present=False)
        # 修改后只剩 R9 与两个网络名，MCU 与传感器被删除
        after = read([C("R9", "RES", {"Value": "4.7k"}, [("1", "1", "3V3", 300), ("2", "2", "I2C_SCL", 340)])])
        r = verify_target({"targetId": "x", "category": "missing_pullup", "net": "I2C_SCL", "supplyNet": "3V3"}, before, after, IDENT)
        self.assertNotEqual("passed", r["status"])

    def test_deleted_load_decoupling_must_not_pass(self):
        before = read([MCU({"vdd": "3V3", "scl": "I2C_SCL"}), SENSOR])
        after = read([C("C9", "CAP", {"Value": "100nF"}, [("1", "1", "3V3", 300), ("2", "2", "GND", 340)], fp="C0603")])
        r = verify_target({"targetId": "y", "category": "missing_decoupling", "net": "3V3"}, before, after, IDENT)
        self.assertNotEqual("passed", r["status"])

    def test_description_self_filled_is_not_manufacturer_evidence(self):
        before = rating_ctx("OLD6V", "6.3V")
        after = rating_ctx("NEW16V", "16V", desc="rated voltage 16V")
        r = verify_target({"targetId": "z", "category": "insufficient_voltage_derating", "designator": "C1", "thresholdV": 7.5}, before, after, IDENT)
        self.assertNotEqual("passed", r["status"])


class ForgedEvidenceReproTests(unittest.TestCase):
    """04B §一/§二 指挥方反例：目标自填证据不得取得已核实地位。"""

    def test_target_carried_fake_evidence_table_must_not_pass_rating(self):
        before = rating_ctx("OLD6V", "6.3V")
        after = rating_ctx("NEW16V", "16V")
        t = {"targetId": "z", "category": "insufficient_voltage_derating", "designator": "C1", "thresholdV": 7.5,
             "evidenceTable": [{"manufacturerPart": "NEW16V", "ratedVoltageV": 16, "sourceSha256": "0" * 64}]}
        r = verify_target(t, before, after, IDENT)
        self.assertNotEqual("passed", r["status"])
        self.assertIn(r["status"], ("unknown", "unsupported"))

    def test_disconnect_plus_unrelated_resistor_and_fake_divider_must_not_pass(self):
        before = cross_ctx()
        after = cross_ctx(net_u2=None, extra=[
            C("R99", "RES", {"Value": "10k"}, [("1", "1", "UNRELATED_A", 500), ("2", "2", "UNRELATED_B", 540)])])
        t = dict(CrossVoltageTests.T,
                 boundsEvidence={"source": {"voltageMax": 5.0, "sha256": "d" * 64},
                                 "target": {"voltageMax": 3.6, "sha256": "e" * 64}},
                 dividerEvidence={"outputMaxV": 3.3, "resistors": ["R99"], "sha256": "f" * 64})
        r = verify_target(t, before, after, IDENT)
        self.assertNotEqual("passed", r["status"])


if __name__ == "__main__":
    unittest.main()
