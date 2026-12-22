"""09 B 项：输入滤波路径与有界自主复核（任务书 09 §3.B）。

覆盖
    1. 输入滤波按「供电入口 → 实际负载 → 到正确回流端的电容路径」判；
    2. 区分同网非电容、错接对端、接插件、其他电源网电容与真实输入电容；
    3. 不把 10–1000 nF 去耦窗口套给输入滤波；
    4. 不按项目名/网名/位号/引脚编号/特定数值预选问题；
    5. 复核每网最多一次，不告诉模型答案，工具必须真返回当前对象的证据；
    6. 无依据/超限/解析失败如实降级，缺项不算完成；
    7. 555 原例与四个派生对照的真实连接。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "09_agent"
sys.path.insert(0, str(ROOT.parent / "src"))
sys.path.insert(0, str(ROOT.parent / "scripts"))

from lce_specguard.evidence_gate import ContextView  # noqa: E402
from lce_specguard09 import facts09 as f09  # noqa: E402
from lce_specguard09 import review09 as r09  # noqa: E402
from lce_specguard09.spec_store import SpecStore  # noqa: E402

REAL_LIB = ROOT / "evidence09" / "spec" / "real"


# ---------------------------------------------------------------- 构图工具

def view_of(*components):
    """构造最小上下文：components 是 (位号, 型号, 值, 封装, [(脚号, 脚名, 网)])。"""
    comps = []
    for des, name, value, footprint, pins in components:
        comps.append({"designator": des, "name": name, "value": value,
                      "footprint": footprint,
                      "pins": [{"pinNumber": n, "pinName": pn, "net": net}
                               for n, pn, net in pins]})
    grouped: dict[str, list[str]] = {}
    for c in comps:
        for p in c["pins"]:
            if p["net"]:
                grouped.setdefault(p["net"], []).append(
                    f"{c['designator']}.{p['pinNumber']}")
    nets = [{"net": k, "pins": sorted(v), "pinCount": len(v)}
            for k, v in sorted(grouped.items())]
    return ContextView({"components": comps, "nets": nets,
                        "summary": {"componentCount": len(comps)}})


CONNECTOR = ("J1", "TYPE-C-31-M-12", None, "USB-C_SMD",
             [("1", "VBUS", "VBUS"), ("2", "GND", "GND")])
IC = ("U1", "TEST-IC", None, "SOT-23-6",
      [("1", "VCC", "VBUS"), ("2", "GND", "GND"), ("3", "OUT", "SIG")])


def with_cap(ref: str, value: str, other: str, *, pin2: str = "2"):
    return (ref, "GRM188", value, "C0603",
            [("1", "1", "VBUS"), (pin2, "2", other)])


# ---------------------------------------------------------------- 路径判据

def test_input_filter_missing_when_no_capacitor():
    view = view_of(CONNECTOR, IC)
    facts = f09.input_filter_path_facts(view, "VBUS")
    assert facts["applies"] is True
    assert facts["state"] == "missing"
    assert facts["trueInputCapacitors"] == []
    assert facts["entry"] == ["J1.1"]
    assert facts["loads"][0]["at"] == "U1.1"
    assert facts["returnNets"] == ["GND"]


def test_input_filter_present_with_true_capacitor():
    view = view_of(CONNECTOR, IC, with_cap("C1", "10uF", "GND"))
    facts = f09.input_filter_path_facts(view, "VBUS")
    assert facts["state"] == "present"
    assert facts["trueInputCapacitors"] == ["C1"]


def test_wrong_return_net_is_not_input_filtering():
    """电容另一端接在信号网 → 不是回流端，路径不成立（状态仍是缺失）。"""
    view = view_of(CONNECTOR, IC, with_cap("C1", "10uF", "SIG"))
    facts = f09.input_filter_path_facts(view, "VBUS")
    assert facts["state"] == "missing"
    assert facts["trueInputCapacitors"] == []
    assert facts["wrongPathCapacitors"] == ["C1"]
    assert facts["hasWrongPathCapacitor"] is True
    cap = next(c for c in facts["capacitors"] if c["ref"] == "C1")
    assert cap["classification"] == f09.CAP_WRONG_RETURN


def test_other_rail_capacitor_does_not_count():
    """别的电源网上的电容不能替本网滤波。"""
    view = view_of(CONNECTOR, IC, with_cap("C1", "10uF", "GND"),
                   ("C9", "GRM188", "100nF", "C0603",
                    [("1", "1", "OTHER"), ("2", "2", "GND")]),
                   ("U2", "TEST-IC", None, "SOT-23-6",
                    [("1", "VDD", "OTHER"), ("2", "VSS", "GND"),
                     ("3", "OUT", "SIG")]))
    facts = f09.input_filter_path_facts(view, "VBUS")
    assert facts["trueInputCapacitors"] == ["C1"]
    others = f09.other_rail_capacitors(view, "VBUS")
    assert [o["ref"] for o in others] == ["C9"]
    assert all(o["ref"] != "C1" for o in others)


def test_same_net_non_capacitor_is_classified_not_counted():
    """同网电阻/接插件不是电容，不得被算成滤波。"""
    view = view_of(CONNECTOR, IC,
                   ("R1", "0603WAF1001T5E", "1kΩ", "R0603",
                    [("1", "1", "VBUS"), ("2", "2", "SIG")]))
    facts = f09.input_filter_path_facts(view, "VBUS")
    assert facts["state"] == "missing"
    kinds = {m["designator"]: m["kind"] for m in facts["nonCapacitorMembers"]}
    assert kinds["J1"] == f09.NONCAP_CONNECTOR
    assert kinds["R1"] == f09.NONCAP_RESISTOR
    assert kinds["U1"] == f09.NONCAP_IC


def test_reversed_pin_number_still_counts():
    """反接脚号（电容第 1 脚接 GND、第 2 脚接本网）也必须识别为真实输入电容。"""
    view = view_of(CONNECTOR, IC,
                   ("C1", "GRM188", "10uF", "C0603",
                    [("1", "1", "GND"), ("2", "2", "VBUS")]))
    facts = f09.input_filter_path_facts(view, "VBUS")
    assert facts["state"] == "present"
    assert facts["trueInputCapacitors"] == ["C1"]


def test_dangling_capacitor_is_not_a_path():
    view = view_of(CONNECTOR, IC,
                   ("C1", "GRM188", "10uF", "C0603",
                    [("1", "1", "VBUS"), ("2", "2", None)]))
    facts = f09.input_filter_path_facts(view, "VBUS")
    assert facts["state"] == "missing"
    assert facts["wrongPathCapacitors"] == ["C1"]
    cap = next(c for c in facts["capacitors"] if c["ref"] == "C1")
    assert cap["classification"] == f09.CAP_DANGLING


def test_decoupling_window_is_not_applied_to_input_filter():
    """输入滤波不套 10–1000 nF 窗口：22 µF bulk 也算输入电容。"""
    view = view_of(CONNECTOR, IC, with_cap("C1", "22uF", "GND"))
    facts = f09.input_filter_path_facts(view, "VBUS")
    assert facts["state"] == "present"
    cap = next(c for c in facts["capacitors"] if c["ref"] == "C1")
    assert cap["valueScreened"] is False
    assert "10 nF~1000 nF" in facts["windowScope"]
    assert "输入" in facts["windowScope"]


def test_not_applicable_without_connector():
    """板内轨（无连接器引入）不适用输入滤波规则。"""
    view = view_of(("U1", "TEST-IC", None, "SOT-23-6",
                    [("1", "VDD", "3V3"), ("2", "GND", "GND")]))
    facts = f09.input_filter_path_facts(view, "3V3")
    assert facts["applies"] is False
    assert facts["state"] == "not-applicable"


def test_not_applicable_without_ic_load():
    """只有接插件、没有 IC 电源脚负载的网络不适用输入滤波规则。"""
    view = view_of(("J2", "XH2.54-2P", None, "CONN-TH_XH2.54-2P",
                    [("1", "1", "VBAT"), ("2", "2", "GND")]))
    facts = f09.input_filter_path_facts(view, "VBAT")
    assert facts["applies"] is False


def test_rule_does_not_depend_on_names_or_designators():
    """同样的拓扑换成完全不同的网名/位号，判定结果必须一致。"""
    a = view_of(CONNECTOR, IC)
    b = view_of(("J77", "TYPE-C-31-M-12", None, "USB-C_SMD",
                 [("9", "PWR", "ZZZ"), ("8", "RET", "QQQ")]),
                ("U88", "TEST-IC", None, "SOT-23-6",
                 [("5", "VCC", "ZZZ"), ("6", "VSS", "QQQ"),
                  ("7", "OUT", "WWW")]))
    fa = f09.input_filter_path_facts(a, "VBUS")
    fb = f09.input_filter_path_facts(b, "ZZZ")
    assert fa["state"] == fb["state"] == "missing"
    assert len(fa["loads"]) == len(fb["loads"]) == 1
    assert len(fa["entry"]) == len(fb["entry"]) == 1
    # 回流端按**负载 IC 的返回脚**推出：原名 GND，改名后是同角色的 QQQ
    assert fa["returnNets"] == ["GND"]
    assert fb["returnNets"] == ["QQQ"]


def test_custom_rail_without_known_voltage_still_detected_structurally():
    """自定义电源网（不在项目电源表里）也按结构识别，不靠网名。"""
    view = view_of(CONNECTOR, IC, with_cap("C1", "10uF", "GND"),
                   ("C9", "GRM188", "100nF", "C0603",
                    [("1", "1", "OTHER"), ("2", "2", "GND")]),
                   ("U2", "TEST-IC", None, "SOT-23-6",
                    [("1", "VDD", "OTHER"), ("2", "VSS", "GND"),
                     ("3", "OUT", "SIG")]))
    assert "OTHER" in {str(n).upper() for n in f09._rail_like_nets(view)}
    assert [o["ref"] for o in f09.other_rail_capacitors(view, "VBUS")] == ["C9"]


# ---------------------------------------------------------------- 复核协议

def card_for(view, net="VBUS"):
    store = SpecStore(REAL_LIB, kind="real")
    return r09.build_card(view, net, store)


def test_recheck_is_limited_to_one_per_net():
    assert r09.MAX_CLARIFICATIONS == 1
    assert r09.MAX_EVIDENCE_TOOLS == 1


def test_trigger_for_input_filter_conflict():
    """模型称滤波齐全但路径事实为空 → 必须触发复核，且给的是事实不是答案。"""
    view = view_of(CONNECTOR, IC)
    card = card_for(view)
    conflicts = r09.conflict_details(card, "BYPASS_PRESENT", "U1.1")
    kinds = [c["kind"] for c in conflicts]
    assert "input-filter-claim-conflict" in kinds
    facts = next(c["facts"] for c in conflicts
                 if c["kind"] == "input-filter-claim-conflict")
    assert facts["trueInputCapacitors"] == []
    assert facts["pathState"] == "missing"
    blob = json.dumps(facts, ensure_ascii=False).lower()
    # 澄清事实里不得出现「正确答案」「应选动作」这类提示
    for banned in ("correct answer", "you should", "missing_input_capacitor",
                   "bypass_present"):
        assert banned not in blob


def test_no_trigger_when_answer_matches_facts():
    view = view_of(CONNECTOR, IC)
    card = card_for(view)
    assert r09.conflict_details(card, "missing_input_capacitor", "U1.1") == []


def test_trigger_for_endpoint_not_on_net():
    view = view_of(CONNECTOR, IC)
    card = card_for(view)
    kinds = [c["kind"] for c in r09.conflict_details(card, "NA", "U9.9")]
    assert "endpoint-not-on-net" in kinds


def test_clarification_message_has_no_verdict_hint():
    view = view_of(CONNECTOR, IC)
    card = card_for(view)
    conflicts = r09.conflict_details(card, "BYPASS_PRESENT", "U1.1")
    msg = r09.clarification_message(conflicts, card)
    blob = json.dumps(msg, ensure_ascii=False).lower()
    for banned in ("missing_input_capacitor", "bypass_present",
                   "correct", "should answer"):
        assert banned not in blob
    assert msg["conflictsWithFieldFacts"]


def test_evidence_protocol_offers_only_readonly_tools():
    view = view_of(CONNECTOR, IC)
    card = card_for(view)
    _prompt, fmt = r09.evidence_protocol(card)
    tools = fmt["properties"]["tool"]["enum"]
    assert set(tools) == set(r09.EVIDENCE_TOOLS) | {"none"}
    for t in tools:
        assert "write" not in t and "apply" not in t and "patch" not in t


def test_evidence_tools_return_current_object_evidence():
    """工具必须真返回跟当前对象对应的证据，不是预设文本。"""
    view = view_of(CONNECTOR, IC)
    card = card_for(view)
    tools = r09.EvidenceTools(view, card, SpecStore(REAL_LIB, kind="real"))
    members = tools.dispatch("net_members", "none")
    assert members["ok"] and members["result"]["net"] == "VBUS"
    assert {m["at"] for m in members["result"]["members"]} == {"J1.1", "U1.1"}
    path = tools.dispatch("supply_path", "none")
    assert path["ok"]
    assert path["result"]["inputFilterPath"]["state"] == "missing"
    pins = tools.dispatch("component_pins", "C1")
    assert pins["ok"] is False and "不存在" in pins["error"]
    spec = tools.dispatch("spec_locate", "U1")
    assert spec["ok"]
    assert spec["result"]["allowedSpecFields"]["available"] is False
    assert len(tools.calls) == 4


def test_evidence_tool_rejects_out_of_scope_argument():
    view = view_of(CONNECTOR, IC)
    card = card_for(view)
    tools = r09.EvidenceTools(view, card, SpecStore(REAL_LIB, kind="real"))
    call = tools.dispatch("net_members", "NOT-ON-THIS-NET")
    assert call["ok"] is False
    assert "不是本网" in call["error"]


def test_recheck_degrades_honestly_on_bad_output():
    """解析失败必须降级，不得拿首答冒充复答。"""
    view = view_of(CONNECTOR, IC)
    card = card_for(view)
    conflicts = r09.conflict_details(card, "BYPASS_PRESENT", "U1.1")

    class Broken:
        calls = []

        def ask(self, *_a, **_k):
            raise TimeoutError("model timeout")

    tools = r09.EvidenceTools(view, card, SpecStore(REAL_LIB, kind="real"))
    trace: dict = {"id": "N1"}
    out = r09.recheck(card, {"verdict": "BYPASS_PRESENT", "at": "U1.1"},
                      conflicts, tools, Broken(), trace)
    assert out["triggered"] is True
    assert out["second"] is None
    assert out["state"] == "degraded"
    assert out["degradedReason"]


def test_recheck_can_revise_answer_with_real_evidence():
    """模型自选取证后改变结论：记录首答、复答与分歧。"""
    view = view_of(CONNECTOR, IC)
    card = card_for(view)
    conflicts = r09.conflict_details(card, "BYPASS_PRESENT", "U1.1")

    class Scripted:
        calls: list = []

        def __init__(self):
            self.n = 0

        def ask(self, _system, _facts, fmt, _label):
            self.n += 1
            if self.n == 1:
                return json.dumps({"tool": "supply_path", "arg": "none"})
            return json.dumps({"count": "0",
                               "verdict": "missing_input_capacitor",
                               "at": "U1.1"})

    tools = r09.EvidenceTools(view, card, SpecStore(REAL_LIB, kind="real"))
    trace: dict = {"id": "N1"}
    out = r09.recheck(card, {"verdict": "BYPASS_PRESENT", "at": "U1.1"},
                      conflicts, tools, Scripted(), trace)
    assert out["second"]["verdict"] == "missing_input_capacitor"
    assert out["diverged"] is True
    assert out["state"] == "revised"
    assert out["toolCalls"][0]["result"]["inputFilterPath"]["state"] == "missing"


def test_recheck_keeps_answer_when_model_stays_wrong():
    """复答仍矛盾：分歧记为 false 但结论保留原文，不替模型改判。"""
    view = view_of(CONNECTOR, IC)
    card = card_for(view)
    conflicts = r09.conflict_details(card, "BYPASS_PRESENT", "U1.1")

    class Stubborn:
        def ask(self, _s, _f, fmt, _label):
            if "tool" in fmt["properties"]:
                return json.dumps({"tool": "none", "arg": "none"})
            out = {"verdict": "BYPASS_PRESENT", "at": "U1.1"}
            if "count" in fmt["properties"]:
                out["count"] = "1+"
            return json.dumps(out)

    tools = r09.EvidenceTools(view, card, SpecStore(REAL_LIB, kind="real"))
    out = r09.recheck(card, {"verdict": "BYPASS_PRESENT", "at": "U1.1"},
                      conflicts, tools, Stubborn(), {"id": "N1"})
    assert out["second"]["verdict"] == "BYPASS_PRESENT"
    assert out["diverged"] is False
    # 事实仍与复答矛盾：最终确认时必须降级
    still = r09.conflict_details(card, out["second"]["verdict"],
                                 out["second"]["at"])
    assert "input-filter-claim-conflict" in [c["kind"] for c in still]


def test_input_net_is_not_judged_by_decoupling_window():
    """连接器输入网不套去耦窗口：bulk 输入电容不得被判成「缺去耦」。"""
    view = view_of(CONNECTOR, IC, with_cap("C1", "22uF", "GND"))
    card = card_for(view)
    kinds = [c["kind"] for c in r09.conflict_details(card, "BYPASS_PRESENT", "U1.1")]
    assert "decoupling-claim-conflict" not in kinds
    assert kinds == []


def test_no_answer_key_or_case_name_in_card():
    """推理卡片里不得出现用例名、答案键、预期故障或评分字段。"""
    view = view_of(CONNECTOR, IC)
    card = card_for(view)
    blob = json.dumps(card, ensure_ascii=False).lower()
    for banned in ("case1", "case2", "case3", "scorecard", "answer_key",
                   "expectedfinding", "expected_finding", "isfalsepositive",
                   "iscoredefect", "fixture", "injected"):
        assert banned not in blob


# ---------------------------------------------------------------- 555 对照

def _case(name: str, base: str = "frozen") -> ContextView:
    return ContextView(json.loads(
        (ROOT / base / name / "input.json").read_text(encoding="utf-8")))


def test_555_original_vbus_has_no_input_capacitor():
    view = _case("case3_555_breathing")
    facts = f09.input_filter_path_facts(view, "VBUS")
    assert facts["applies"] is True
    assert facts["state"] == "missing"
    assert facts["trueInputCapacitors"] == []
    assert facts["loads"][0]["at"] == "U4.4"
    assert facts["returnNets"] == ["GND"]


def test_555_original_untouched():
    """原冻结拓扑必须逐字节不变。"""
    import hashlib
    p = ROOT / "frozen" / "case3_555_breathing" / "input.json"
    assert hashlib.sha256(p.read_bytes()).hexdigest() == (
        "5651886c74c1e25fec35d272656278ae0b1b2c11d857d8a1552115304992a456")


@pytest.mark.parametrize("case,net,state,true_caps,wrong", [
    ("filt_555_nofilter_rename", "USB5V", "missing", [], False),
    ("filt_555_added", "VBUS", "present", ["C90"], False),
    ("filt_555_wrongend", "VBUS", "missing", [], True),
    ("filt_555_restored", "VBUS", "present", ["C90"], False),
])
def test_555_filter_contrasts_follow_real_connections(case, net, state,
                                                     true_caps, wrong):
    view = _case(case, "derived09")
    facts = f09.input_filter_path_facts(view, net)
    assert facts["state"] == state
    assert facts["trueInputCapacitors"] == true_caps
    assert facts["hasWrongPathCapacitor"] is wrong


def test_555_filter_contrasts_are_reversible():
    """四个对照都必须能按反向映射还原回原拓扑。"""
    manifest = json.loads(
        (ROOT / "derived09" / "manifest.json").read_text(encoding="utf-8"))
    for name in ("filt_555_nofilter_rename", "filt_555_added",
                 "filt_555_wrongend", "filt_555_restored"):
        assert manifest[name]["inverse"]["reversible"] is True, name
        assert manifest[name]["inverse"]["problems"] == []
        assert manifest[name]["changes"]


def test_555_filter_contrasts_keep_electrical_roles():
    """改名例只改位号与网名，不改任何剩余连接的角色。"""
    manifest = json.loads(
        (ROOT / "derived09" / "manifest.json").read_text(encoding="utf-8"))
    rename = manifest["filt_555_nofilter_rename"]
    assert rename["designators"] and rename["inverseDesignators"]
    assert rename["nets"] == {"VBUS": "USB5V"}
    # wrongend 的电容另一端必须是 LEDC_A（信号侧），不是 GND
    wrong = manifest["filt_555_wrongend"]
    assert wrong["capOtherNet"] == "LEDC_A"
