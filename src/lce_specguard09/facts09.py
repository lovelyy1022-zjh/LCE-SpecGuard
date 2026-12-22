# -*- coding: utf-8 -*-
"""09 输入滤波**路径**事实层（任务书 09 §3.B.3）。

08 的输入滤波判据是「本网电容数 > 0」（``facts08.screen_input_filter``）。这条判据
在 555 板 VBUS 上给出 ``capacitorCount: 0``，但模型仍答 ``BYPASS_PRESENT``，说明
「数电容」不足以让模型说清**这条滤波到底成不成立**。09 把输入滤波拆成一条可核查的
路径事实：

    供电入口（连接器引入点）
        → 实际负载（本网上真正吃电的 IC 电源脚）
            → 到**正确回流端**的电容路径（电容另一端必须落在该负载的返回地上）

于是下面这些「看起来有电容、其实不是输入滤波」的情况都能被逐颗说清，而不是靠
一个计数糊过去：

    sameNetNonCapacitor   同网非电容（电阻/电感/连接器），不构成滤波
    wrongReturnNet        电容另一端错接到别的网（信号网/另一电源轨），不是回流端
    connectorOnly         只有接插件，没有任何电容
    otherRailCapacitor    别的电源网上的电容（本网没沾），不能替本网滤波
    trueInputCapacitor    真正跨「本网 ↔ 正确回流端」的输入电容

硬约束
    - **不套去耦窗口**：10–1000 nF 是板内电源网的网络级去耦窗口，与输入 bulk
      电容无关。本模块只用「是否存在到正确回流端的电容路径」，不筛容值
      （容值只作为事实列出）。
    - 不按项目名、网名、位号、引脚编号或特定数值预选问题：入口/负载/回流端全部
      由拓扑推出，判定只按项目筛查规则陈述。
    - 缺原始手册时**不得**声称已证实违反器件手册；只能陈述「项目筛查规则」下的
      结论，并给出下一步核查建议。
"""
from __future__ import annotations

from typing import Any

from lce_specguard.evidence_gate import (GROUND_NETS, is_capacitor, is_connector,
                                         is_ic, is_resistor, _prop)
from lce_specguard.facts08 import (pin_is_return, pin_is_supply, return_nets,
                                   supply_input_pins, capacitor_facts)

SCHEMA_VERSION = "09.1"

#: 输入滤波项目筛查规则（与去耦窗口明确分开；报告与 JSON 同源）
INPUT_FILTER_PATH_RULE = (
    "输入滤波按『供电入口 → 实际负载 → 到正确回流端的电容路径』判断："
    "由连接器引入、且直接为 IC 电源输入脚供电的网络上，须至少有一颗电容"
    "另一端落在该负载的返回地上。同网非电容、错接对端、仅接插件、"
    "其他电源网上的电容都不构成输入滤波。"
)
#: 去耦窗口的适用范围说明（防止把 10–1000 nF 套到输入滤波上）
DECOUPLING_WINDOW_SCOPE = (
    "10 nF~1000 nF 是板内电源网的**网络级去耦**窗口，只用于板内产生的电源轨；"
    "连接器引入的输入网按输入滤波路径判，输入 bulk 电容不受该窗口约束。"
)

#: 电容分类词表（对外稳定，报告与测试共用）
CAP_TRUE = "trueInputCapacitor"
CAP_WRONG_RETURN = "wrongReturnNet"
CAP_OTHER_RAIL = "otherRailCapacitor"
CAP_SIGNAL_OTHER = "wrongNonReturnNet"
CAP_DANGLING = "danglingCapacitor"

#: 非电容成员分类
NONCAP_RESISTOR = "resistor"
NONCAP_CONNECTOR = "connector"
NONCAP_IC = "ic"
NONCAP_OTHER = "other"


def _classify_non_cap(designator: str, comp: dict) -> str:
    if is_connector(designator, comp):
        return NONCAP_CONNECTOR
    if is_resistor(comp):
        return NONCAP_RESISTOR
    if is_ic(designator, comp):
        return NONCAP_IC
    return NONCAP_OTHER


def load_return_nets(view, net: str) -> list[str]:
    """本网**实际负载**（IC 电源脚）的返回地集合。

    只认本网负载 IC 自己的返回脚所在网 + 全局地名单里真实存在的网，
    这样 ``VDD_DW``（返回 BATN）这类局部参考地不会被漏掉，也不会把工程里
    根本不存在的 ``DGND`` 当成参考地。
    """
    present = set(view.nets)
    found: set[str] = set(GROUND_NETS) & present
    loads = supply_input_pins(view, net)
    for load in loads:
        des = load["designator"]
        comp = view.components.get(des) or {}
        for p in comp.get("pins") or []:
            pnet = p.get("net")
            if not pnet or str(pnet) not in present:
                continue
            if str(pnet) == net:
                continue
            if pin_is_return(p.get("pinName")) or str(pnet).upper() in GROUND_NETS:
                found.add(str(pnet))
    return sorted(found)


def capacitor_paths(view, net: str) -> list[dict]:
    """逐颗列出本网电容的**另一端落点**与分类（不筛容值）。"""
    returns = set(load_return_nets(view, net))
    rails = _rail_like_nets(view)
    out: list[dict] = []
    for cap in capacitor_facts(view, net):
        des = cap["ref"]
        others = [str(x) for x in (cap.get("to") or []) if x]
        if not others:
            kind = CAP_DANGLING
            why = "电容另一端没有网络（悬空），不构成滤波路径"
        else:
            hit_return = sorted(set(others) & returns)
            if hit_return:
                kind = CAP_TRUE
                why = f"另一端落在负载返回地 {hit_return}"
            else:
                other_rail = sorted(x for x in others if x.upper() in rails)
                if other_rail:
                    kind = CAP_OTHER_RAIL
                    why = f"另一端接在别的电源网 {other_rail}，不是本网负载的回流端"
                else:
                    kind = CAP_WRONG_RETURN
                    why = f"另一端接在 {others}，不是本网负载的返回地"
        out.append({
            "ref": des,
            "model": cap.get("model"),
            "nF": cap.get("nF"),
            "nFSource": cap.get("nFSource"),
            "otherNets": others,
            "classification": kind,
            "why": why,
            # 容值只作事实，不参与输入滤波判定（明确写出来，避免被当成窗口筛查）
            "valueScreened": False,
        })
    return sorted(out, key=lambda c: c["ref"])


def _rail_like_nets(view) -> set[str]:
    """像电源网的网集合（**按结构判**，不靠网名）。

    只认两种：精确命中项目电源表，或者本网真的挂着 IC 电源输入脚。
    刻意不用前缀模糊匹配，也不靠网名猜——否则 ````OTHER`` 这类自定义轨
    会被漏掉，而 ``BATN`` 这类电池负极会被 ``BAT`` 前缀误判成电源轨。
    """
    from lce_specguard.evidence_gate import RAIL_VOLTAGE_HINTS
    out = {str(n).upper() for n in view.nets} & set(RAIL_VOLTAGE_HINTS)
    for net in view.nets:
        if supply_input_pins(view, net):
            out.add(str(net).upper())
    return out


def non_capacitor_members(view, net: str) -> list[dict]:
    """本网非电容成员（电阻/接插件/IC/其他），逐项列出用途分类。"""
    out: list[dict] = []
    for at in sorted(view.net_members(net)):
        des = str(at).split(".")[0]
        comp = view.components.get(des) or {}
        if is_capacitor(comp):
            continue
        kind = _classify_non_cap(des, comp)
        pin_name = None
        for p in comp.get("pins") or []:
            if str(p.get("pinNumber")) == str(at).split(".", 1)[-1]:
                pin_name = p.get("pinName")
                break
        out.append({"at": at, "designator": des, "kind": kind,
                    "pinName": pin_name,
                    "note": {
                        NONCAP_CONNECTOR: "供电入口（连接器/端子），本身不是滤波元件",
                        NONCAP_RESISTOR: "同网非电容（电阻），不构成输入滤波",
                        NONCAP_IC: "实际负载或同网 IC 引脚",
                        NONCAP_OTHER: "同网非电容成员",
                    }[kind]})
    return out


def other_rail_capacitors(view, net: str) -> list[dict]:
    """**别的电源网**上的电容（本网一点没沾），明确列出「不能替本网滤波」。"""
    out: list[dict] = []
    rails = _rail_like_nets(view)
    members = set(view.net_members(net))
    for other in sorted(view.nets):
        if str(other) == str(net) or str(other).upper() not in rails:
            continue
        for cap in capacitor_facts(view, other):
            des = cap["ref"]
            if any(str(a).split(".")[0] == des for a in members):
                continue
            out.append({"ref": des, "rail": other, "nF": cap.get("nF"),
                        "to": cap.get("to"),
                        "note": f"挂在 {other} 上，本网 {net} 没有这颗电容"})
    return out


def input_filter_path_facts(view, net: str) -> dict:
    """一网一份输入滤波路径事实卡（供模型、报告与规则筛查共用）。

    ``applies`` 只在「本网有连接器引入点 **且** 有 IC 电源脚负载」时为真——
    这是输入滤波规则本身的适用范围，不是对某个项目的预选。
    """
    entry = [at for at in sorted(view.net_members(net))
             if is_connector(str(at).split(".")[0],
                             view.components.get(str(at).split(".")[0]) or {})]
    loads = supply_input_pins(view, net)
    returns = load_return_nets(view, net)
    caps = capacitor_paths(view, net)
    noncaps = non_capacitor_members(view, net)
    others = other_rail_capacitors(view, net)
    true_caps = [c for c in caps if c["classification"] == CAP_TRUE]
    wrong = [c for c in caps if c["classification"] in
             (CAP_WRONG_RETURN, CAP_OTHER_RAIL, CAP_SIGNAL_OTHER, CAP_DANGLING)]
    applies = bool(entry and loads)
    if not applies:
        state = "not-applicable"
    elif true_caps:
        state = "present"
    else:
        # 只要没有真正的输入电容路径，就是「缺失」。若网上有电容但另一端错接，
        # 这些电容会逐颗列在 wrongPathCapacitors 里说明为什么不成立——
        # 但状态词仍是 missing，避免把「有电容所以不缺」当成结论。
        state = "missing"
    return {
        "schemaVersion": SCHEMA_VERSION,
        "net": net,
        "rule": INPUT_FILTER_PATH_RULE,
        "windowScope": DECOUPLING_WINDOW_SCOPE,
        "applies": applies,
        "entry": entry,
        "loads": loads,
        "returnNets": returns,
        "capacitors": caps,
        "trueInputCapacitors": [c["ref"] for c in true_caps],
        "wrongPathCapacitors": [c["ref"] for c in wrong],
        "hasWrongPathCapacitor": bool(wrong),
        "nonCapacitorMembers": noncaps,
        "otherRailCapacitors": others,
        "state": state,
        "screened": applies,
        "missingEvidence": [] if (not applies or true_caps) else
                           ([f"{net}.inputCapacitorPath"] if not wrong else []),
        "note": ("输入滤波只看是否存在『入口→负载→正确回流端』的电容路径，"
                 "不套 10 nF~1000 nF 去耦窗口；容值仅作事实列出。"),
    }


def net_power_facts(view, net: str) -> dict:
    """一网的供电/回流基础事实（供复核工具返回与当前对象对应的证据）。"""
    return {
        "schemaVersion": SCHEMA_VERSION,
        "net": net,
        "members": sorted(view.net_members(net)),
        "supplyPins": [x["at"] for x in supply_input_pins(view, net)],
        "returnNets": return_nets(view, net),
        "loadReturnNets": load_return_nets(view, net),
        "capacitors": [{"ref": c["ref"], "nF": c["nF"], "to": c["to"]}
                       for c in capacitor_facts(view, net)],
        "resistors": [{"at": at, "value": _prop(view.components.get(str(at).split(".")[0]) or {},
                                                "Value", "value")}
                      for at in sorted(view.net_members(net))
                      if is_resistor(view.components.get(str(at).split(".")[0]) or {})],
    }


def component_two_pin_facts(view, designator: str) -> dict:
    """某颗两脚件的两端落点（供模型按需查「元件两脚」）。"""
    comp = view.components.get(designator)
    if not comp:
        return {"ok": False, "designator": designator, "error": "器件不存在"}
    return {
        "ok": True,
        "schemaVersion": SCHEMA_VERSION,
        "designator": designator,
        "name": comp.get("name") or comp.get("componentName"),
        "value": comp.get("value"),
        "footprint": comp.get("footprint"),
        "isCapacitor": is_capacitor(comp),
        "pins": [{"pinNumber": p.get("pinNumber"), "pinName": p.get("pinName"),
                  "net": p.get("net")} for p in comp.get("pins") or []],
    }


def spec_field_allowlist(layer: dict | None) -> dict:
    """给模型的**规格字段白名单**：只允许可核验原件里的这几项。

    任务书 09 §4 要求「只传当前原理图事实、通用规则、当次工具结果和允许的规格
    字段」。这里把允许的字段固定下来：数值、单位、参数名、适用条件、原件标识、
    页码/表格位置、原件哈希。**不传**工程自报属性、模拟条目、答案键或历史答案。
    """
    if not layer or not layer.get("verifiable"):
        return {"available": False,
                "reason": (layer or {}).get("nextStep") or "无可用可核验规格字段"}
    v = layer["verifiable"]
    return {
        "available": True,
        "fields": {
            "parameterName": v.get("parameterName"),
            "value": v.get("valueV"),
            "unit": v.get("unit"),
            "conditions": v.get("conditions"),
            "documentId": v.get("documentId"),
            "revision": v.get("revision"),
            "page": v.get("page"),
            "table": v.get("table"),
            "sourceSha256": v.get("sourceSha256"),
            "entryId": v.get("entryId"),
        },
        "scopeNote": "该数值是厂家原件里的参数；与本项目 1.5 倍降额阈值的比较属项目筛查，不是厂家极限",
    }


def compare_with_project_threshold(value_v: float | None, rail_v: float | None,
                                   derating: float) -> dict:
    """把**真实额定值**与「工作电压 × 项目降额系数」比较（等于阈值算满足）。

    明确标注这是**项目筛查阈值**，不是厂家极限。
    """
    if value_v is None:
        return {"comparable": False, "reason": "缺少可核验额定值",
                "thresholdV": None, "satisfied": None}
    if rail_v is None:
        return {"comparable": False, "reason": "缺少该网工作电压证据",
                "thresholdV": None, "satisfied": None}
    threshold = round(rail_v * derating, 9)
    return {
        "comparable": True,
        "ratedV": value_v,
        "railVoltageV": rail_v,
        "deratingFactor": derating,
        "thresholdV": threshold,
        "calculation": f"{value_v:g}V vs {derating:g} x {rail_v:g}V = {threshold:g}V",
        "satisfied": value_v >= threshold,
        "relation": ("equal" if abs(value_v - threshold) < 1e-9 else
                     "above" if value_v > threshold else "below"),
        "scope": "项目筛查阈值（不是厂家极限）",
    }
