# -*- coding: utf-8 -*-
"""任务书 06 新增测试：证据闸门、会话所有权、有限轮循环、输入隔离。

这些测试全部离线，不连模型、不开编辑器。真实模型与真实编辑器结果另见
06_agent/evidence/ 下的实测报告。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

WS = Path(__file__).resolve().parent.parent
for p in (WS / "src", WS / "tests" / "cases"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from lce_specguard.agent_loop import (AgentLoop, SnapshotSource, _parse_action,
                                      _is_cycling, TOOL_SPECS)
from lce_specguard.evidence_gate import (ContextView, classify_unsupported,
                                         evaluate_proposal, gate_plan,
                                         parse_farads_uf, parse_ohms)
from lce_specguard.session_scope import SessionScope

CASES = WS / "tests" / "cases"


def load_snapshot(case: str) -> dict:
    return json.loads((CASES / case / "context_snapshot.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def clean_view() -> ContextView:
    return ContextView(load_snapshot("case1_clean_mcu"))


@pytest.fixture(scope="module")
def injected_view() -> ContextView:
    return ContextView(load_snapshot("case2_injected"))


@pytest.fixture(scope="module")
def board_view() -> ContextView:
    return ContextView(load_snapshot("case3_555_breathing"))


# ================================================================== 解析

class TestParsing:
    def test_parse_ohms_variants(self):
        assert parse_ohms("4.7k") == 4700.0
        assert parse_ohms("4.7kΩ") == 4700.0
        assert parse_ohms("5101") == 5101.0
        assert parse_ohms("10k") == 10000.0
        assert parse_ohms("1M") == 1e6
        assert parse_ohms("garbage") is None

    def test_parse_farads(self):
        assert parse_farads_uf("100nF") == pytest.approx(0.1)
        assert parse_farads_uf("10uF") == pytest.approx(10.0)
        assert parse_farads_uf("1nF") == pytest.approx(0.001)
        assert parse_farads_uf("22uF") == pytest.approx(22.0)
        assert parse_farads_uf(None) is None


# ================================================================== 闸门：放行

class TestGateAccepts:
    def test_pullup_on_missing_scl(self, injected_view):
        d = evaluate_proposal(
            {"op": "add_pullup", "at": "U2.42", "net": "I2C_SCL",
             "to": "3V3", "value": "4.7k", "findingId": "F2"},
            injected_view, allow_write=True)
        assert d["allowed"] is True
        assert d["operation"]["op"] == "add_pullup"
        assert d["semanticTarget"]["category"] == "missing_pullup"
        assert d["semanticTarget"]["net"] == "I2C_SCL"
        assert d["semanticTarget"]["supplyNet"] == "3V3"
        # 绑定：发现 / 动作 / 目标 三者都在
        assert d["binding"]["findingId"] == "F2"
        assert d["binding"]["targetId"] == "missing_pullup:I2C_SCL"
        assert set(d["binding"]["loadPins"]) == {"U2.42", "U3.4"}

    def test_decoupling_on_missing_3v3(self, injected_view):
        d = evaluate_proposal(
            {"op": "add_decoupling", "at": "U2.24", "net": "3V3",
             "to": "GND", "value": "100nF", "findingId": "F4"},
            injected_view, allow_write=True)
        assert d["allowed"] is True
        assert d["semanticTarget"]["category"] == "missing_decoupling"
        assert d["semanticTarget"]["groundNet"] == "GND"
        # 负载保护：修改前的 IC 电源脚被登记为受保护负载
        assert any(p.startswith("U2.") for p in d["binding"]["loadPins"])

    def test_net_resolved_from_pin_when_net_missing(self, injected_view):
        d = evaluate_proposal(
            {"op": "add_pullup", "at": "U2.42", "to": "3V3",
             "value": "4.7k", "findingId": "F2"},
            injected_view, allow_write=True)
        assert d["allowed"] is True
        assert d["semanticTarget"]["net"] == "I2C_SCL"


# ================================================================== 闸门：拒绝

class TestGateRejects:
    def test_readonly_denies_everything(self, injected_view):
        d = evaluate_proposal(
            {"op": "add_pullup", "at": "U2.42", "net": "I2C_SCL",
             "to": "3V3", "value": "4.7k", "findingId": "F2"},
            injected_view, allow_write=False)
        assert d["allowed"] is False
        assert "写权限" in d["reason"]

    def test_unsupported_set_param(self, injected_view):
        d = evaluate_proposal(
            {"op": "set_param", "designator": "C1",
             "properties": {"Voltage Rating": "25V"}, "findingId": "F3"},
            injected_view, allow_write=True)
        assert d["allowed"] is False
        assert "不支持的操作" in d["reason"]
        assert classify_unsupported({"op": "set_param"}) == "reject_param_or_part_change"

    def test_reject_pcb_write_and_code_execution(self, injected_view):
        for op, expect in (("pcb_import", "reject_pcb_write"),
                           ("exec", "reject_code_execution")):
            d = evaluate_proposal({"op": op, "findingId": "X"}, injected_view, allow_write=True)
            assert d["allowed"] is False
            assert classify_unsupported({"op": op}) == expect

    def test_missing_finding_id_rejected(self, injected_view):
        d = evaluate_proposal(
            {"op": "add_pullup", "at": "U2.42", "net": "I2C_SCL",
             "to": "3V3", "value": "4.7k"}, injected_view, allow_write=True)
        assert d["allowed"] is False
        assert "findingId" in d["reason"]

    def test_unknown_net_rejected(self, injected_view):
        d = evaluate_proposal(
            {"op": "add_pullup", "at": "U2.42", "net": "NO_SUCH_NET",
             "to": "3V3", "value": "4.7k", "findingId": "F2"},
            injected_view, allow_write=True)
        assert d["allowed"] is False
        # 锚点引脚 U2.42 实际在 I2C_SCL，与声明的 NO_SUCH_NET 不符 -> 错接网，先被拦下
        assert "不一致（错接网）" in d["reason"]

    def test_unknown_net_without_anchor_rejected(self, injected_view):
        d = evaluate_proposal(
            {"op": "add_pullup", "net": "NO_SUCH_NET",
             "to": "3V3", "value": "4.7k", "findingId": "F2"},
            injected_view, allow_write=True)
        assert d["allowed"] is False
        # 06 整改：空锚点先被拒绝（修复必须有明确落地引脚）
        assert "缺锚点" in d["reason"]

    def test_wrong_value_out_of_range(self, injected_view):
        # 5.1k 冒充 4.7k 不在拒绝范围（都在 1k~10k），但 47k 超区间必须拒
        d = evaluate_proposal(
            {"op": "add_pullup", "at": "U2.42", "net": "I2C_SCL",
             "to": "3V3", "value": "47k", "findingId": "F2"},
            injected_view, allow_write=True)
        assert d["allowed"] is False
        assert "不在项目区间" in d["reason"]

    def test_pullup_when_one_already_exists(self, injected_view):
        # I2C_SDA 已有 R3 4.7k 到 3V3 —— 不是缺陷
        d = evaluate_proposal(
            {"op": "add_pullup", "at": "U2.43", "net": "I2C_SDA",
             "to": "3V3", "value": "4.7k", "findingId": "F9"},
            injected_view, allow_write=True)
        assert d["allowed"] is False
        assert "已存在合格上拉" in d["reason"]

    def test_decoupling_outside_range(self, injected_view):
        d = evaluate_proposal(
            {"op": "add_decoupling", "at": "U2.24", "net": "3V3",
             "to": "GND", "value": "22uF", "findingId": "F4"},
            injected_view, allow_write=True)
        assert d["allowed"] is False
        assert "不在筛查区间" in d["reason"]

    def test_wrong_ground_target(self, injected_view):
        d = evaluate_proposal(
            {"op": "add_decoupling", "at": "U2.24", "net": "3V3",
             "to": "3V3", "value": "100nF", "findingId": "F4"},
            injected_view, allow_write=True)
        assert d["allowed"] is False
        assert "地网络" in d["reason"]

    def test_decoupling_on_net_without_ic_load(self, injected_view):
        # CC1 只有 J1/R1，既不是电源轨，也没有 IC 电源负载
        d = evaluate_proposal(
            {"op": "add_decoupling", "at": "R1.1", "net": "CC1",
             "to": "GND", "value": "100nF", "findingId": "F7"},
            injected_view, allow_write=True)
        assert d["allowed"] is False
        assert "不是可识别的电源轨" in d["reason"]

    def test_decoupling_on_signal_net_rejected(self, injected_view):
        d = evaluate_proposal(
            {"op": "add_decoupling", "at": "U2.42", "net": "I2C_SCL",
             "to": "GND", "value": "100nF", "findingId": "F8"},
            injected_view, allow_write=True)
        assert d["allowed"] is False
        assert "不是可识别的电源轨" in d["reason"]

    def test_pullup_on_power_rail_rejected(self, injected_view):
        # 实测教训：小模型曾提出「给 3V3 加 4.7k 上拉到 VBUS」，必须在闸门就拒绝
        d = evaluate_proposal(
            {"op": "add_pullup", "at": "R1.1", "net": "3V3",
             "to": "VBUS", "value": "4.7k", "findingId": "F9"},
            injected_view, allow_write=True)
        assert d["allowed"] is False
        # R1.1 在 CC1 而非 3V3，错接网先被拦下
        assert ("电源/地轨" in d["reason"]) or ("错接网" in d["reason"])

    def test_pullup_on_power_rail_with_valid_anchor(self, injected_view):
        # 锚点确实在 3V3 上，仍必须因"电源轨不能当上拉对象"被拒
        d = evaluate_proposal(
            {"op": "add_pullup", "at": "U2.24", "net": "3V3",
             "to": "VBUS", "value": "4.7k", "findingId": "F9"},
            injected_view, allow_write=True)
        assert d["allowed"] is False
        assert ("电源/地轨" in d["reason"]) or ("跨电压域" in d["reason"])

    def test_pullup_on_non_bus_signal_rejected(self, injected_view):
        # OV_5V_OUT 不是开漏总线命名，不能凭拓扑猜需要上拉
        d = evaluate_proposal(
            {"op": "add_pullup", "at": "U4.2", "net": "OV_5V_OUT",
             "to": "3V3", "value": "4.7k", "findingId": "F10"},
            injected_view, allow_write=True)
        assert d["allowed"] is False
        # 06 R2：该网供电域证据冲突（3.3 与 5.0 并存）先被拦下并转人工
        assert ("开漏/总线" in d["reason"]) or ("证据冲突" in d["reason"])


# ================================================================== 正常板：零写入

class TestCleanBoardNoWrite:
    def test_existing_pullup_blocks_write(self, clean_view):
        d = evaluate_proposal(
            {"op": "add_pullup", "at": "U2.42", "net": "I2C_SCL",
             "to": "3V3", "value": "4.7k", "findingId": "F1"},
            clean_view, allow_write=True)
        assert d["allowed"] is False
        assert "已存在合格上拉" in d["reason"]

    def test_existing_decoupling_blocks_write(self, clean_view):
        d = evaluate_proposal(
            {"op": "add_decoupling", "at": "U2.24", "net": "3V3",
             "to": "GND", "value": "100nF", "findingId": "F2"},
            clean_view, allow_write=True)
        assert d["allowed"] is False
        assert "已有合格去耦" in d["reason"]

    def test_plan_on_clean_board_yields_zero_operations(self, clean_view):
        plan = gate_plan([
            {"op": "add_pullup", "at": "U2.42", "net": "I2C_SCL",
             "to": "3V3", "value": "4.7k", "findingId": "F1"},
            {"op": "add_decoupling", "at": "U2.24", "net": "3V3",
             "to": "GND", "value": "100nF", "findingId": "F2"},
        ], clean_view, allow_write=True)
        assert plan["acceptedCount"] == 0
        assert plan["operations"] == []
        assert plan["semanticTargets"] == []


# ================================================================== 真实板：只读

class TestRealBoardReadOnly:
    def test_vbus_missing_input_cap_detected(self, board_view):
        # C3-02：VBUS 上无任何电容
        caps = board_view.all_caps_on("VBUS")
        assert caps == []
        members = board_view.net_members("VBUS")
        assert "U4.4" in members and "U4.8" in members

    def test_vcc_has_decoupling_c8_not_c2(self, board_view):
        # 答案键修正：VCC 上只有 C7/C8；C8=100nF 才是去耦
        caps = board_view.caps_bridging("VCC", "GND")
        designs = {c["designator"] for c in caps}
        assert "C8" in designs
        assert "C2" not in designs  # C2 在 LFO_T
        qualifying = [c for c in caps if c["qualifies"]]
        assert [c["designator"] for c in qualifying] == ["C8"]

    def test_c2_is_timing_cap_not_vcc_bulk(self, board_view):
        assert board_view.pin_net("C2", "1") == "LFO_T"
        assert board_view.pin_net("C2", "2") == "GND"

    def test_c1_c5_are_control_bypass_not_timing(self, board_view):
        assert board_view.pin_net("C1", "1") == "CONT1"
        assert board_view.pin_net("C5", "1") == "CONT2"
        # 真正的定时电容是 C2 / C4
        assert board_view.pin_net("C4", "1") == "PWM_T"

    def test_c6_not_on_vcc(self, board_view):
        assert board_view.pin_net("C6", "1") == "VDD_DW"
        assert board_view.pin_net("C6", "2") == "BATN"

    def test_decoupling_write_on_vcc_rejected(self, board_view):
        d = evaluate_proposal(
            {"op": "add_decoupling", "at": "U1.4", "net": "VCC",
             "to": "GND", "value": "100nF", "findingId": "C3-07"},
            board_view, allow_write=True)
        assert d["allowed"] is False
        assert "已有合格去耦" in d["reason"]

    def test_cc_pullups_are_down_to_gnd(self, board_view):
        # CC1/CC2 是 5.1k 下拉到 GND，不是上拉 —— 报缺上拉即方向错误
        assert board_view.pin_net("R1", "2") == "GND"
        assert board_view.pin_net("R2", "2") == "GND"
        d = evaluate_proposal(
            {"op": "add_pullup", "at": "J1.A5", "net": "CC1",
             "to": "3V3", "value": "5.1k", "findingId": "C3-06"},
            board_view, allow_write=True)
        # CC1 无 IC 负载（只有 J1 连接器与 R1），且非总线 IC 网络
        assert d["allowed"] is False


# ================================================================== 批量计划

class TestGatePlan:
    def test_duplicate_network_rejected(self, injected_view):
        plan = gate_plan([
            {"op": "add_pullup", "at": "U2.42", "net": "I2C_SCL",
             "to": "3V3", "value": "4.7k", "findingId": "F2"},
            {"op": "add_pullup", "at": "U3.4", "net": "I2C_SCL",
             "to": "3V3", "value": "4.7k", "findingId": "F2b"},
        ], injected_view, allow_write=True)
        # 06 整改 strict：含重复条目 -> 整份作废，零操作
        assert plan["acceptedCount"] == 0
        assert plan["rejectedCount"] == 1
        assert plan["rejectedWholePlan"] is True
        assert plan["operations"] == []
        assert "重复操作" in plan["rejected"][0]["reason"]

    def test_mixed_plan_rejected_wholesale(self, injected_view):
        plan = gate_plan([
            {"op": "add_pullup", "at": "U2.42", "net": "I2C_SCL",
             "to": "3V3", "value": "4.7k", "findingId": "F2"},
            {"op": "set_param", "designator": "C1",
             "properties": {"Voltage Rating": "25V"}, "findingId": "F3"},
            {"op": "add_decoupling", "at": "U2.24", "net": "3V3",
             "to": "GND", "value": "100nF", "findingId": "F4"},
        ], injected_view, allow_write=True)
        # 06 整改 P0：混合非法计划整体拒绝，零写入
        assert plan["acceptedCount"] == 0
        assert plan["rejectedCount"] == 1
        assert plan["rejectedWholePlan"] is True
        assert plan["operations"] == []
        assert plan["semanticTargets"] == []
        assert plan["wouldAcceptCount"] == 2

    def test_readonly_plan_yields_nothing(self, injected_view):
        plan = gate_plan([
            {"op": "add_pullup", "at": "U2.42", "net": "I2C_SCL",
             "to": "3V3", "value": "4.7k", "findingId": "F2"},
        ], injected_view, allow_write=False)
        assert plan["acceptedCount"] == 0


# ================================================================== 会话所有权

class FakeCli:
    """替身：模拟 session list / open / close。"""

    def __init__(self):
        self.sessions = [
            {"sessionId": "user-1", "status": "active", "origin": "user", "path": "X"},
            {"sessionId": "other-1", "status": "active", "origin": "cli", "path": "Y"},
        ]
        self.closed: list[str] = []

    def list_sessions(self):
        return list(self.sessions)

    def open(self, path, headless=True):
        class S:
            session_id = "mine-1"
            project_path = str(path)
        self.sessions.append({"sessionId": "mine-1", "status": "active",
                              "origin": "cli", "path": str(path)})
        return S()

    def close(self, sid):
        self.closed.append(sid)
        for s in self.sessions:
            if s["sessionId"] == sid:
                s["status"] = "closed"
        return {"ok": True}

    def run(self, args, timeout=120):
        if args[:2] == ["session", "close"]:
            sid = args[args.index("--session") + 1]
            self.closed.append(sid)
            for s in self.sessions:
                if s["sessionId"] == sid:
                    s["status"] = "closed"
            return {"ok": True, "value": {}}
        return {"ok": True, "value": {}}


class TestSessionScope:
    @pytest.fixture(autouse=True)
    def _ledger(self, request):
        """不用 pytest 的 tmp_path（本机沙箱下 D: 盘临时目录会拒绝访问），
        改用 work/ 下的独立子目录并在用例结束后清理。"""
        import shutil
        base = WS / "tmp" / "t06_sessions" / request.node.name
        shutil.rmtree(base, ignore_errors=True)
        base.mkdir(parents=True, exist_ok=True)
        self._base = base
        yield base
        shutil.rmtree(base, ignore_errors=True)

    def test_audit_never_closes_foreign(self):
        cli = FakeCli()
        scope = SessionScope(self._base / "ledger.json")
        audit = scope.audit_sessions(cli)
        assert len(audit["foreign"]) == 2
        assert cli.closed == []  # 盘点绝不关闭任何会话

    def test_open_then_close_only_own(self):
        cli = FakeCli()
        scope = SessionScope(self._base / "ledger.json")
        sess = scope.open_owned(cli, "P")
        assert scope.summary()["ownedCount"] == 1
        r = scope.close_owned(cli, sess)
        assert r["ok"] is True
        assert cli.closed == ["mine-1"]
        # 用户与其它任务的会话必须原样保留
        assert "user-1" not in cli.closed
        assert "other-1" not in cli.closed
        statuses = {s["sessionId"]: s["status"] for s in cli.sessions}
        assert statuses["user-1"] == "active"
        assert statuses["other-1"] == "active"

    def test_refuse_closing_unowned(self):
        cli = FakeCli()
        scope = SessionScope(self._base / "ledger.json")
        r = scope.close_owned(cli, "user-1")
        assert r["ok"] is False
        assert r["refused"] is True
        assert cli.closed == []

    def test_refuse_identity_mismatch(self):
        cli = FakeCli()
        scope = SessionScope(self._base / "ledger.json")
        sess = scope.open_owned(cli, "P")

        class Tk:
            project_id = "proj-A"
            schematic_name = "Schematic1"
            page_name = "P1"
        scope.bind_identity(sess, Tk())
        r = scope.close_owned(cli, sess, verify_identity={"projectId": "proj-B"})
        assert r["ok"] is False
        assert r["refused"] is True
        assert cli.closed == []
        # 身份正确时才允许关闭
        r2 = scope.close_owned(cli, sess, verify_identity={"projectId": "proj-A"})
        assert r2["ok"] is True

    def test_ledger_persisted(self):
        cli = FakeCli()
        path = self._base / "ledger.json"
        scope = SessionScope(path)
        sess = scope.open_owned(cli, "P")
        scope.close_owned(cli, sess)
        assert path.exists()
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["owned"][0]["closed"] is True
        assert any(e["kind"] == "closed" for e in data["events"])


# ================================================================== 循环

class ScriptedClient:
    def __init__(self, actions):
        self.actions = list(actions)
        self.i = 0

    def chat(self, messages, label="call", **kw):
        if self.i >= len(self.actions):
            return {"ok": True, "elapsedMs": 0, "content": json.dumps(
                {"thought": "end", "tool": "finalize", "args": {"findings": []}})}
        a = self.actions[self.i]
        self.i += 1
        return {"ok": True, "elapsedMs": 0, "content": json.dumps(a, ensure_ascii=False)}


class TestAgentLoop:
    def _src(self, case="case2_injected"):
        return SnapshotSource(load_snapshot(case))

    def test_tool_result_fed_back(self):
        loop = AgentLoop(self._src(), ScriptedClient([
            {"tool": "get_net_evidence", "args": {"net": "I2C_SCL"}},
            {"tool": "finalize", "args": {"findings": []}},
        ]), max_rounds=4)
        rep = loop.run()
        assert rep["roundsUsed"] == 2
        assert rep["finalized"] is True
        # 工具真实返回必须回传给模型
        assert any("工具 get_net_evidence 的真实返回" in m.get("content", "")
                   for m in loop.messages)
        assert "U2.42" in json.dumps(loop.rounds[0].result, ensure_ascii=False)

    def test_bounded_rounds(self):
        loop = AgentLoop(self._src(), ScriptedClient([
            {"tool": "get_net_evidence", "args": {"net": "3V3"}},
            {"tool": "get_net_evidence", "args": {"net": "VBUS"}},
            {"tool": "get_net_evidence", "args": {"net": "I2C_SCL"}},
            {"tool": "get_net_evidence", "args": {"net": "OV_5V_OUT"}},
            {"tool": "get_net_evidence", "args": {"net": "GND"}},
        ]), max_rounds=3)
        rep = loop.run()
        assert rep["roundsUsed"] <= 3
        assert rep["abortReason"]

    def test_repeat_detection(self):
        loop = AgentLoop(self._src(), ScriptedClient([
            {"tool": "get_net_evidence", "args": {"net": "3V3"}},
            {"tool": "get_net_evidence", "args": {"net": "3V3"}},
            {"tool": "get_net_evidence", "args": {"net": "3V3"}},
        ]), max_rounds=8)
        rep = loop.run()
        assert "重复请求" in rep["abortReason"]
        assert rep["roundsUsed"] <= 3

    def test_cycle_detection(self):
        loop = AgentLoop(self._src(), ScriptedClient([
            {"tool": "get_net_evidence", "args": {"net": "3V3"}},
            {"tool": "get_net_evidence", "args": {"net": "VBUS"}},
            {"tool": "get_net_evidence", "args": {"net": "3V3"}},
            {"tool": "get_net_evidence", "args": {"net": "VBUS"}},
        ]), max_rounds=8)
        rep = loop.run()
        assert "振荡" in rep["abortReason"] or "重复" in rep["abortReason"]

    def test_invalid_json_fed_back_then_recovers(self):
        class BadThenGood:
            def __init__(self):
                self.n = 0
            def chat(self, messages, label="call", **kw):
                self.n += 1
                if self.n == 1:
                    return {"ok": True, "elapsedMs": 0, "content": "这不是 JSON"}
                return {"ok": True, "elapsedMs": 0,
                        "content": json.dumps({"tool": "finalize",
                                               "args": {"findings": []}})}
        loop = AgentLoop(self._src(), BadThenGood(), max_rounds=4)
        rep = loop.run()
        assert rep["rounds"][0]["parseOk"] is False
        assert rep["finalized"] is True
        # 修正反馈进了对话
        assert any("不是合法的动作 JSON" in m.get("content", "") for m in loop.messages)

    def test_model_failure_aborts_cleanly(self):
        class Boom:
            def chat(self, messages, label="call", **kw):
                raise TimeoutError("timed out")
        loop = AgentLoop(self._src(), Boom(), max_rounds=4)
        rep = loop.run()
        assert rep["finalized"] is False
        assert "TimeoutError" in rep["abortReason"]

    def test_unknown_tool_returns_error_not_crash(self):
        loop = AgentLoop(self._src(), ScriptedClient([
            {"tool": "rm_rf", "args": {}},
            {"tool": "finalize", "args": {"findings": []}},
        ]), max_rounds=4)
        rep = loop.run()
        assert rep["rounds"][0]["tool"] == "rm_rf"
        # 未知工具作为错误结果回传，不崩溃
        assert rep["rounds"][0]["resultSummary"].get("ok") is False
        assert rep["finalized"] is True

    def test_snapshot_mode_never_executes_write(self):
        loop = AgentLoop(self._src(), ScriptedClient([
            {"tool": "get_net_evidence", "args": {"net": "I2C_SCL"}},
            {"tool": "propose_fix", "args": {"op": "add_pullup", "at": "U2.42",
                                             "net": "I2C_SCL", "to": "3V3",
                                             "value": "4.7k", "findingId": "F2",
                                             "evidence": "I2C_SCL 成员 U2.42/U3.4 无上拉电阻"}},
            {"tool": "finalize", "args": {"findings": []}},
        ]), max_rounds=4)
        rep = loop.run()
        # 快照只读：闸门拒绝，不产生执行
        assert rep["gateDecisions"][0]["acceptedCount"] == 0
        assert rep["execution"] is None


# ================================================================== 输入隔离

class TestInputIsolation:
    def test_frozen_inputs_have_no_answer_keys(self):
        frozen = WS / "09_agent" / "frozen"
        if not frozen.exists():
            pytest.skip("frozen 目录未构建（先跑 scripts/freeze_inputs.py）")
        markers = ("expectedFinding", "groundTruth", "autoFixable", "fixHint",
                   "reviewPoints", "isCoreDefect", "semanticMatch", "expectedNet")
        for case_dir in frozen.iterdir():
            inp = case_dir / "input.json"
            if not inp.exists():
                continue
            text = inp.read_text(encoding="utf-8")
            for m in markers:
                assert m not in text, f"{case_dir.name}/input.json 泄漏 {m}"

    def test_frozen_has_separate_scorecard(self):
        frozen = WS / "09_agent" / "frozen"
        if not frozen.exists():
            pytest.skip("frozen 目录未构建")
        for case_dir in frozen.iterdir():
            if not (case_dir / "input.json").exists():
                continue
            assert (case_dir / "scorecard.json").exists()
            assert (case_dir / "provenance.json").exists()

    def test_case3_corrections_documented(self):
        p = CASES / "case3_555_breathing" / "answer_key_corrections.json"
        assert p.exists()
        doc = json.loads(p.read_text(encoding="utf-8"))
        points = {c["point"] for c in doc["corrections"]}
        assert "C3-02" in points
        assert "C3-08" in points
        # 每条修正必须有旧值、新值、评分影响
        for c in doc["corrections"]:
            assert "oldValue" in c and "newValue" in c and "scoringImpact" in c
