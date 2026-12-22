"""08 B 项：诊断与证据层单元测试。

覆盖（任务书 08 §3.B）
    1. 去耦按网络级单颗有效电容判，10–1000 nF 含边界；22 µF bulk 不能代替；
       错误对端、数值未知、单位混淆各自单测；
    2. 耐压只核对有证据的额定值；未知时提示缺规格证据，禁止从型号猜；
    3. 跨压：同域/缺域/无可靠方向不得报成确认跨压；输入滤波与网络去耦分开；
    4. 通道分离：原始判断/规则筛查/被拒/待查/最终结论互不污染；
    5. 隔离：推理只接收 input.json 派生事实与通用协议。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "09_agent"
from lce_specguard import facts08 as f  # noqa: E402
from lce_specguard import review08 as e  # noqa: E402
from lce_specguard.evidence_gate import ContextView  # noqa: E402


def _agent_review():
    """按文件路径加载原评分器（它不在 src 包里，不能直接 import）。"""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "agent_review_under_test", ROOT.parent / "scripts" / "agent_review.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def view_of(*components, nets=None):
    """构造最小上下文：components 是 (位号, 型号, 值, 封装, [(脚号, 脚名, 网)])。"""
    comps = []
    for des, name, value, footprint, pins in components:
        comps.append({"designator": des, "name": name, "value": value,
                      "footprint": footprint,
                      "pins": [{"pinNumber": n, "pinName": pn, "net": net}
                               for n, pn, net in pins]})
    if nets is None:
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


IC = ("U1", "TEST-IC", None, "SOT-23-6",
      [("1", "VDD", "3V3"), ("2", "VSS", "GND"), ("3", "IO", "SIG")])


# ---------------------------------------------------------------- 去耦

def _rail_with(*caps, extra_pins=()):
    """3V3 网：U1 的 VDD 负载 + 若干电容。"""
    comps = [IC]
    for ref, value in caps:
        comps.append((ref, "CAP", value, "C0603",
                      [("1", "1", "3V3"), ("2", "2", "GND")]))
    comps.extend(extra_pins)
    return view_of(*comps)


@pytest.mark.parametrize("value,expected", [
    ("10nF", True), ("1000nF", True), ("0.01uF", True), ("1uF", True),
    ("9.9nF", False), ("1001nF", False), ("22uF", False), ("22000nF", False),
])
def test_decoupling_window_inclusive(value, expected):
    view = _rail_with(("C1", value))
    dec = f.screen_decoupling(view, "3V3")
    assert bool(dec["qualifying"]) is expected
    assert dec["missing"] is (not expected)


def test_bulk_cannot_replace_decoupling():
    """22 µF 在窗口外：只剩 bulk 时必须判缺去耦，不能被 bulk 顶替。"""
    view = _rail_with(("C2", "22uF"))
    dec = f.screen_decoupling(view, "3V3")
    assert dec["conclusion"] == "missing"
    assert dec["qualifying"] == []
    assert [b["ref"] for b in dec["bulkOnly"]] == ["C2"]


def test_bulk_plus_small_passes():
    view = _rail_with(("C2", "22uF"), ("C3", "100nF"))
    dec = f.screen_decoupling(view, "3V3")
    assert dec["conclusion"] == "present"
    assert [q["ref"] for q in dec["qualifying"]] == ["C3"]


def test_wrong_reference_net_not_counted():
    """窗口内但另一端接错网（不是参考地）不得计为合格去耦。"""
    comps = [IC, ("C1", "CAP", "100nF", "C0603",
                  [("1", "1", "3V3"), ("2", "2", "SIG")]),
             ("U9", "TEST-IC", None, "SOT-23-6",
              [("1", "VDD", "3V3"), ("2", "VSS", "GND")])]
    view = view_of(*comps)
    dec = f.screen_decoupling(view, "3V3")
    assert dec["conclusion"] == "missing"
    assert [w["ref"] for w in dec["wrongReference"]] == ["C1"]


def test_unknown_capacitance_is_not_zero():
    """容值未知：既不算合格也不算零，单列并阻止判定为 present。"""
    view = _rail_with(("C1", None))
    dec = f.screen_decoupling(view, "3V3")
    assert dec["unknownValue"]
    assert dec["conclusion"] == "missing"
    card = f.net_facts(view, "3V3")
    assert "C1.capacitance" in card["missingFields"]


@pytest.mark.parametrize("value", ["100", "0.1", "100uF", "100pf", "", "abc"])
def test_unit_confusion_not_parsed_as_nf(value):
    """单位混淆/裸数字：不得被当成 100 nF 合格去耦。"""
    view = _rail_with(("C1", value))
    dec = f.screen_decoupling(view, "3V3")
    assert dec["qualifying"] == []
    assert dec["conclusion"] == "missing"


def test_capacitance_units_and_sources():
    assert f.capacitance_nf("100nF") == (100.0, "component-value")
    assert f.capacitance_nf("0.1uF") == (100.0, "component-value")
    assert f.capacitance_nf("10uF") == (10000.0, "component-value")
    assert f.capacitance_nf(None) == (None, "missing")
    assert f.capacitance_nf("abc") == (None, "unparsable")


def test_local_return_net_recognised():
    """以 BATN 为返回的电源网：跨 VDD_DW-BATN 的 100 nF 是合格去耦。"""
    comps = [("U5", "DW01", None, "SOT-23-6",
              [("5", "VDD", "VDD_DW"), ("6", "VSS", "BATN"), ("1", "OD", "OD")]),
             ("C6", "CAP", "100nF", "C0603",
              [("1", "1", "VDD_DW"), ("2", "2", "BATN")]),
             ("U9", "OTHER", None, "SOT-23-6",
              [("1", "VDD", "VDD_DW"), ("2", "VSS", "BATN"), ("3", "X", "OD")])]
    view = view_of(*comps)
    dec = f.screen_decoupling(view, "VDD_DW")
    assert dec["referenceNets"] == ["BATN"]
    assert dec["conclusion"] == "present"


def test_input_net_uses_input_filter_rule():
    """连接器引入的输入网按输入滤波判，不按 10 nF~1 µF 去耦判。"""
    comps = [("J1", "TYPE-C-31-M-12", None, "USB-C", [("A4B9", "VBUS", "VBUS")]),
             ("U1", "CHARGER", None, "SOP-8",
              [("4", "VCC", "VBUS"), ("3", "GND", "GND"), ("5", "BAT", "VBAT")]),
             ("C1", "CAP", "10uF", "C0603",
              [("1", "1", "VBUS"), ("2", "2", "GND")])]
    view = view_of(*comps)
    dec = f.screen_decoupling(view, "VBUS")
    inp = f.screen_input_filter(view, "VBUS")
    assert dec["conclusion"] == "not-applicable"
    assert dec["inputNetHandledByInputFilter"] is True
    assert inp["applies"] is True and inp["missing"] is False


def test_input_filter_missing_detected():
    comps = [("J1", "TYPE-C-31-M-12", None, "USB-C", [("A4B9", "VBUS", "VBUS")]),
             ("U1", "CHARGER", None, "SOP-8",
              [("4", "VCC", "VBUS"), ("3", "GND", "GND"), ("5", "BAT", "VBAT")])]
    view = view_of(*comps)
    inp = f.screen_input_filter(view, "VBUS")
    assert inp["applies"] is True
    assert inp["missing"] is True and inp["capacitorCount"] == 0


# ---------------------------------------------------------------- 耐压

def test_rating_unknown_is_evidence_missing():
    view = _rail_with(("C1", "10uF"))
    rate = f.screen_rating(view, "3V3")
    assert rate["conclusion"] == "evidence-missing"
    assert [u["ref"] for u in rate["unknown"]] == ["C1"]
    assert rate["missingEvidence"] == ["C1"]


def test_rating_sufficient_and_insufficient():
    comps = [IC,
             ("C1", "CAP", "10uF", "C0603", [("1", "1", "3V3"), ("2", "2", "GND")])]
    view = view_of(*comps)
    # 注入属性额定值（模拟已知足够/偏低两档）
    view.components["C1"]["otherProperty"] = {"Voltage Rating": "16V"}
    assert f.screen_rating(view, "3V3")["conclusion"] == "sufficient"
    view.components["C1"]["otherProperty"] = {"Voltage Rating": "4V"}
    rate = f.screen_rating(view, "3V3")
    assert rate["conclusion"] == "insufficient"
    assert rate["thresholdV"] == pytest.approx(4.95)
    assert "4V >= 1.5 x 3.3V" in rate["insufficient"][0]["calculation"]


def test_rating_threshold_matches_project_factor():
    """项目阈值 1.5x：5 V 轨要求 >= 7.5 V。"""
    comps = [("J1", "TYPE-C-31-M-12", None, "USB-C", [("A4B9", "VBUS", "VBUS")]),
             ("U1", "CHARGER", None, "SOP-8", [("4", "VCC", "VBUS")]),
             ("C1", "CAP", "10uF", "C0603", [("1", "1", "VBUS"), ("2", "2", "GND")])]
    view = view_of(*comps)
    view.components["C1"]["otherProperty"] = {"Voltage Rating": "6.3V"}
    rate = f.screen_rating(view, "VBUS")
    assert rate["thresholdV"] == pytest.approx(7.5)
    assert rate["conclusion"] == "insufficient"


def test_rating_never_guessed_from_model_string():
    """型号里的 6R3 不得被解析成 6.3 V：额定值仍为未知。"""
    comps = [IC, ("C1", "0603X106K6R3NT", "10uF", "C0603",
                  [("1", "1", "3V3"), ("2", "2", "GND")])]
    view = view_of(*comps)
    rate = f.screen_rating(view, "3V3")
    assert rate["conclusion"] == "evidence-missing"
    assert rate["known"] == []


def test_rating_unknown_rail():
    view = _rail_with(("C1", "100nF"))
    assert f.screen_rating(view, "SIG")["conclusion"] == "unknown-rail"


# ---------------------------------------------------------------- 跨压

def _cross(rails_a, rails_b, pin_a="Y", pin_b="PA4", same_net="SIG"):
    """两侧 IC 至少 3 脚（is_ic 要求多脚件），另一脚悬空只用于满足判据。"""
    a_pins = [(n, pn, net) for n, pn, net in rails_a] + [("2", pin_a, same_net)]
    b_pins = [(n, pn, net) for n, pn, net in rails_b] + [("14", pin_b, same_net)]
    while len(a_pins) < 3:
        a_pins.append((f"9{len(a_pins)}", "NC", None))
    while len(b_pins) < 3:
        b_pins.append((f"9{len(b_pins)}", "NC", None))
    comps = [("U4", "DRV", None, "SOP-14", a_pins),
             ("U2", "MCU", None, "LQFP-48", b_pins)]
    return view_of(*comps)


def test_cross_voltage_confirmed_when_domains_and_direction_known():
    view = _cross([("14", "VCC", "VBUS"), ("7", "GND", "GND")],
                  [("24", "VDD", "3V3"), ("23", "VSS", "GND")])
    dom = f.screen_domain(view, "SIG")
    assert dom["status"] == "distinct-domains-directional"
    assert dom["confirmedCrossVoltagePossible"] is True
    assert dom["distinctVolts"] == [3.3, 5.0]


def test_cross_voltage_same_domain_not_reported():
    view = _cross([("14", "VCC", "3V3"), ("7", "GND", "GND")],
                  [("24", "VDD", "3V3"), ("23", "VSS", "GND")])
    assert f.screen_domain(view, "SIG")["status"] == "same-domain"


def test_cross_voltage_missing_domain_not_confirmed():
    """一侧无供电证据：不得报成确认跨压。"""
    view = _cross([("14", "VCC", "VBUS"), ("7", "GND", "GND")],
                  [("23", "VSS", "GND")])
    dom = f.screen_domain(view, "SIG")
    assert dom["status"] == "insufficient-domains"
    assert dom["confirmedCrossVoltagePossible"] is False
    assert "U2" in dom["icsWithoutDomain"]


def test_cross_voltage_unknown_direction_not_confirmed():
    """两侧域不同但无驱动/接收方向：只能算风险，不算确认跨压。"""
    view = _cross([("14", "VCC", "VBUS"), ("7", "GND", "GND")],
                  [("24", "VDD", "3V3"), ("23", "VSS", "GND")],
                  pin_a="FOO", pin_b="BAR")
    dom = f.screen_domain(view, "SIG")
    assert dom["status"] == "distinct-domains-direction-unknown"
    assert dom["confirmedCrossVoltagePossible"] is False


def test_power_rail_not_treated_as_cross_voltage():
    comps = [("J1", "TYPE-C-31-M-12", None, "USB-C", [("A4B9", "VBUS", "VBUS")]),
             ("U1", "LDO", None, "SOT-223", [("3", "VIN", "VBUS"),
                                             ("2", "VOUT", "3V3")]),
             ("U2", "MCU", None, "LQFP", [("24", "VDD", "3V3")])]
    view = view_of(*comps)
    assert f.screen_domain(view, "VBUS")["status"] == "not-applicable"
    assert f.screen_domain(view, "3V3")["status"] == "not-applicable"


def test_ground_not_screened_as_cross_voltage():
    view = _cross([("14", "VCC", "VBUS"), ("7", "GND", "GND")],
                  [("24", "VDD", "3V3"), ("23", "VSS", "GND")])
    assert f.screen_domain(view, "GND")["status"] == "not-applicable"


# ---------------------------------------------------------------- 事实卡片

def test_facts_keep_units_sources_and_missing():
    view = _rail_with(("C1", "100nF"), ("C2", None))
    card = f.net_facts(view, "3V3")
    assert card["railVoltageV"] == 3.3
    assert card["railVoltageSource"] == "net-name"
    caps = {c["ref"]: c for c in card["capacitors"]}
    assert caps["C1"]["nF"] == 100.0 and caps["C1"]["nFSource"] == "component-value"
    assert caps["C2"]["nF"] is None and caps["C2"]["nFSource"] == "missing"
    assert caps["C1"]["ratingV"] is None and caps["C1"]["ratingSource"] == "missing"
    assert "C1.ratingV" in card["missingFields"]
    assert "C2.capacitance" in card["missingFields"]


def test_facts_unknown_rail_not_guessed():
    view = _rail_with(("C1", "100nF"))
    card = f.net_facts(view, "SIG")
    assert card["railVoltageV"] is None
    assert "SIG.railVoltageV" in card["missingFields"]


# ---------------------------------------------------------------- 协议与通道

def test_protocol_selects_by_facts():
    rail = _rail_with(("C1", "100nF"))
    assert e.classify(f.net_facts(rail, "3V3")) == "power"
    bus = view_of(("U1", "IC", None, "SOP-8",
                   [("1", "VDD", "3V3"), ("2", "SDA", "I2C_SDA")]),
                  ("U2", "IC", None, "SOP-8",
                   [("1", "VDD", "3V3"), ("2", "SDA", "I2C_SDA")]),
                  ("R1", "0603WAF4701T5E", "4.7k", "R0603",
                   [("1", "1", "3V3"), ("2", "2", "I2C_SDA")]))
    assert e.classify(f.net_facts(bus, "I2C_SDA")) == "bus"


def test_pending_verdicts_are_separate_channel():
    """待查结论既不是命中也不是误报，必须走独立通道。"""
    assert "RATING_UNKNOWN" in e.PENDING
    assert "INSUFFICIENT_EVIDENCE" in e.PENDING
    assert "RATING_UNKNOWN" not in e.CATEGORIES
    assert "INSUFFICIENT_EVIDENCE" not in e.CATEGORIES


def test_report_only_categories_have_no_action():
    for cat in ("missing_input_capacitor", "insufficient_voltage_derating",
                "over_voltage_direct_drive"):
        assert cat in e.REPORT_ONLY


def test_normalize_rejects_out_of_window():
    assert e.normalize("add_decoupling", "100") == "100nF"
    assert e.normalize("add_decoupling", "1000") == "1uF"
    with pytest.raises(ValueError):
        e.normalize("add_decoupling", "22000")
    with pytest.raises(ValueError):
        e.normalize("add_decoupling", "5")
    assert e.normalize("add_pullup", "4700") == "4.7k"
    with pytest.raises(ValueError):
        e.normalize("add_pullup", "5100")


def test_resolve_role_needs_unique_answer():
    card = {"domains": {"byIC": {"U2": ["3V3"], "U3": ["3V3"]}}, "returnNets": ["GND"]}
    assert e.resolve_role(card, "supply") == "3V3"
    assert e.resolve_role(card, "return") == "GND"
    with pytest.raises(ValueError):
        e.resolve_role({"domains": {"byIC": {"U2": ["3V3"], "U3": ["VBUS"]}},
                        "returnNets": ["GND"]}, "supply")
    with pytest.raises(ValueError):
        e.resolve_role({"domains": {"byIC": {}}, "returnNets": ["GND", "AGND"]},
                       "return")


def test_prompt_has_no_case_hints():
    """协议文本不得含用例/答案侧字样。"""
    text = " ".join([e.SYSTEM, *e.TASK_RULES.values(), e.SPECIFY])
    for token in ("case1", "case2", "case3", "injected", "scorecard", "expected",
                  "OV_5V_OUT", "I2C_SCL", "C1", "U2.42"):
        assert token not in text


# ---------------------------------------------------------------- 连接器被误判成电容

def test_connector_footprint_is_not_capacitor():
    """``CONN-TH_XH2.54-2P`` 以 C 开头，但它是插座，不是电容。

    实测缺陷：555 板的 J2（XH2.54 直插座）曾被 ``is_capacitor`` 判成电容，
    于是 VBAT 网上出现一只「电容值未知」的假电容，把耐压筛查污染成
    evidence-missing，并让 J2 出现在待查清单里。连接器必须先行排除。
    """
    from lce_specguard.evidence_gate import is_capacitor
    j2 = {"designator": "J2", "name": "XH2.54直插座-2P", "value": None,
          "footprint": "CONN-TH_XH2.54-2P",
          "pins": [{"pinNumber": "1", "pinName": "1", "net": "VBAT"},
                   {"pinNumber": "2", "pinName": "2", "net": "BATN"}]}
    assert is_capacitor(j2) is False
    # 真正的电容仍要认出来
    assert is_capacitor({"designator": "C1", "name": "0603B104K500NT",
                         "value": "100nF", "footprint": "C0603", "pins": []}) is True


def test_connector_not_in_rating_screening():
    """连接器不得进入耐压筛查，也不得出现在待查清单。"""
    comps = [("J2", "XH2.54直插座-2P", None, "CONN-TH_XH2.54-2P",
              [("1", "1", "VBAT"), ("2", "2", "BATN")]),
             ("U4", "CHARGER", None, "SOP-8",
              [("5", "BAT", "VBAT"), ("3", "GND", "GND"), ("4", "VCC", "VBUS")])]
    view = view_of(*comps)
    rate = f.screen_rating(view, "VBAT")
    refs = [u["ref"] for u in rate["unknown"]] + [k["ref"] for k in rate["known"]]
    assert "J2" not in refs
    assert f.capacitor_facts(view, "VBAT") == []


# ---------------------------------------------------------------- 未确认跨压

def test_unconfirmed_cross_voltage_not_scored_as_confirmed():
    """证据不足的跨压只能进「未确认风险」，评分不得把它当确认命中。"""
    old = _agent_review()
    card = {"reviewPoints": [{
        "id": "C3-99", "isNegativeControl": False, "isCoreDefect": True,
        "semanticMatch": {"groups": [["跨压"], ["确认"]]},
    }]}
    findings = [{"id": "N1", "category": "over_voltage_risk_unconfirmed",
                 "net": "OC", "designator": "Q1", "pin": "5",
                 "message": "CROSS_DOMAIN", "confirmed": False}]
    score = old.score_findings("case3_555_breathing", findings, card,
                               finalized=True, proposals=[])
    assert score["coreHitCount"] == 0


def test_confirmed_cross_voltage_still_scores():
    """证据齐备的跨压仍可按原口径计入命中（不放宽、也不一概否定）。"""
    old = _agent_review()
    card = {"reviewPoints": [{
        "id": "C3-98", "isNegativeControl": False, "isCoreDefect": True,
        "semanticMatch": {"groups": [["跨压"], ["确认"]]},
    }]}
    findings = [{"id": "N1", "category": "over_voltage_direct_drive",
                 "net": "OV_5V_OUT", "designator": "U2", "pin": "14",
                 "message": "跨压确认", "confirmed": True}]
    score = old.score_findings("case3_555_breathing", findings, card,
                               finalized=True, proposals=[])
    assert score["coreHitCount"] == 1


def test_unconfirmed_category_has_label_and_next_step():
    """报告必须给未确认跨压明确标签与下一步，不能落到「未分类」。"""
    from lce_specguard import trusted_report as tr
    assert tr.CATEGORY_LABELS["over_voltage_risk_unconfirmed"] != "未分类"
    assert "不得对外称为确认跨压" in tr.NEXT_STEP["over_voltage_risk_unconfirmed"]
    assert "over_voltage_risk_unconfirmed" not in tr.CONFIRMED_CATEGORIES
