# -*- coding: utf-8 -*-
"""08 通用电气事实层：单位、数值来源、缺失字段与四类确定性筛查。

职责边界（任务书 08 §3.B）
    - 只从 ``input.json`` 派生事实、通用协议与项目阈值生成卡片；
    - 保留元件型号、端点、单位、数值来源与缺失字段，未知一律写 null/缺失清单，
      **绝不当成零**；
    - 程序可以做单位换算、筛查、证据核验与计划编译，但**不替模型下结论**：
      本模块的输出只用于（a）给模型的事实卡片，（b）与模型判断分列展示的规则
      筛查通道。规则筛查不计模型命中（任务书 08 §3.B.4）。

禁止事项
    - 不读用例 ID、目录名、答案键、预期故障、预选故障对象、标准修复或评分反馈；
    - 不从器件型号字符串猜耐压（型号里的 ``6R3``/``100`` 一律不解析为额定值）；
    - 不写任何工程、不调用编辑器、不调用模型。
"""
from __future__ import annotations

import re
from typing import Any

from .evidence_gate import (GROUND_NETS, _prop, is_capacitor, is_ic, is_resistor,
                            parse_farads_uf, parse_ohms, rail_voltage)

# ---------------------------------------------------------------- 项目阈值
#: 去耦筛查窗口：10 nF ~ 1000 nF（含边界）。22 µF 的 bulk 不在窗口内，
#: 因此**不能**代替该筛查项（任务书 08 §3.B.1）。
DECOUPLING_MIN_NF = 10.0
DECOUPLING_MAX_NF = 1000.0
#: 耐压降额系数（项目阈值）：额定值须 >= 1.5 x 轨电压。
DERATING_FACTOR = 1.5
#: 上拉项目策略（沿用 06/07，不得放宽）
PULLUP_POLICY_OHMS = 4700.0
PULLUP_POLICY_TOLERANCE = 0.01
PULLUP_RANGE_OHMS = (1000.0, 10000.0)

#: 可作为「电源输入脚」的引脚名前缀（用于去耦负载与输入滤波判定）
SUPPLY_PIN_PREFIXES = ("VCC", "VDD", "VIN", "VBUS", "VBAT", "VSYS", "VM",
                       "AVDD", "DVDD", "VDDA", "VDDIO", "V+")
#: 引脚名里代表「返回/地」的前缀（用于确定局部参考地）
RETURN_PIN_PREFIXES = ("VSS", "GND", "AGND", "DGND", "VEE", "0V")

#: 引脚方向提示（只作为事实列出，方向结论仍由模型给）
DRIVER_PIN_HINTS = ("Y", "Q", "OUT", "DO", "TX", "TXD", "SDO", "MOSI", "SCK",
                    "SCL", "SDA", "PWM", "LED", "GATE", "DRV", "VOUT")
RECEIVER_PIN_HINTS = ("IN", "DI", "RX", "RXD", "SDI", "MISO", "EN", "CE", "CS",
                      "RESET", "RST", "TRIG", "THRES", "CONT", "PA", "PB", "PC",
                      "PD", "IO", "GPIO")

#: 去耦判据的文本（中文报告与 JSON 同源）
DECOUPLING_RULE = ("同一电源网与其局部参考地之间，至少一颗容值落在 10 nF~1000 nF"
                   "（含边界）的有效电容；bulk（如 22 µF）不计入该筛查项")
INPUT_FILTER_RULE = ("由连接器引入、且直接为 IC 电源输入脚（VCC/VDD/VIN 等）供电的"
                     "网络，若网上没有任何电容，则判输入滤波缺失；与网络级去耦分开表述")
#: 两条规则的适用范围（决定该用哪一条判该网，不能混用）
RULE_SCOPE = ("连接器引入的输入网按『输入滤波』判（其 bulk 输入电容就是该规则要求的电容）；"
              "板内产生的电源轨按『网络级去耦 10 nF~1000 nF』判。混用会把合格的输入 bulk "
              "误判成缺去耦，或把板内轨的 bulk 误当成合格去耦")
RATING_RULE = "电容额定耐压须 >= 项目降额系数 1.5 x 该网标称电压；额定值未知时只提示缺规格证据"


# ---------------------------------------------------------------- 单位换算

def capacitance_nf(value: Any) -> tuple[float | None, str]:
    """把电容值文本换算成 nF，并给出**数值来源**。

    返回 ``(nF, source)``，``source`` 取值：
    ``"component-value"`` 工程 Value 字段；``"property"`` 属性表字段；
    ``"missing"`` 字段缺失；``"unparsable"`` 有值但单位/数字无法识别。
    """
    if value is None or str(value).strip() == "":
        return None, "missing"
    uf = parse_farads_uf(value)
    if uf is None:
        return None, "unparsable"
    return uf * 1000.0, "component-value"


def cap_value_source(comp: dict) -> tuple[Any, str]:
    """取电容 Value 与它的字段来源（工程 Value 优先，其次 otherProperty）。"""
    raw = comp.get("value")
    if raw not in (None, ""):
        return raw, "value"
    raw = _prop(comp, "Value", "value")
    if raw not in (None, ""):
        return raw, "otherProperty"
    return None, "missing"


def resistance_ohms(comp: dict) -> tuple[float | None, str]:
    raw, src = cap_value_source(comp)
    if src == "missing":
        return None, "missing"
    ohms = parse_ohms(raw)
    return ohms, ("component-value" if ohms is not None else "unparsable")


# ---------------------------------------------------------------- 引脚分类

def pin_is_supply(name: Any) -> bool:
    """该引脚名是否是电源输入脚（VCC/VDD/VIN…）。"""
    up = str(name or "").upper()
    if not up:
        return False
    return any(up.startswith(p) for p in SUPPLY_PIN_PREFIXES)


def pin_is_return(name: Any) -> bool:
    up = str(name or "").upper()
    if not up:
        return False
    return any(up.startswith(p) for p in RETURN_PIN_PREFIXES)


def pin_direction_hint(name: Any) -> str:
    """只给出**名称层面**的方向提示，供模型参考；不做最终方向判定。"""
    up = str(name or "").upper()
    if not up:
        return "unknown"
    driver = any(up.startswith(h) or up.endswith(h) for h in DRIVER_PIN_HINTS)
    receiver = any(up.startswith(h) for h in RECEIVER_PIN_HINTS)
    if driver and not receiver:
        return "driver-hint"
    if receiver and not driver:
        return "receiver-hint"
    if driver and receiver:
        return "ambiguous-hint"
    return "unknown"


def is_connector_pin(designator: str, comp: dict) -> bool:
    """连接器/端子/开关类器件：视为板外引入点。"""
    from .evidence_gate import is_connector
    return is_connector(designator, comp)


# ---------------------------------------------------------------- 供电域

def supply_voltage(view, net: str) -> tuple[float | None, str]:
    """该电源网的标称电压与**来源**。

    只承认一种来源：网络名**精确命中**项目电源表（``net-name``）。刻意不做前缀
    模糊匹配——``VDD_DW``（DW01 经 R6 接 VBAT 的供电）会被 ``VDD`` 前缀误判成
    3.3 V，``BATN``（电池负极）会被 ``BAT`` 误判成 4.2 V。名称不在表内即返回
    ``(None, "unknown-name")``，由报告按「缺电压证据」处理，不猜。
    """
    from .evidence_gate import RAIL_VOLTAGE_HINTS
    up = str(net or "").upper()
    if not up:
        return None, "missing"
    if up in RAIL_VOLTAGE_HINTS:
        return RAIL_VOLTAGE_HINTS[up], "net-name"
    return None, "unknown-name"


def _pin_name(view, at: str) -> Any:
    if "." not in str(at):
        return None
    des, num = str(at).split(".", 1)
    for p in view.pins_of(des):
        if str(p.get("pinNumber")) == num:
            return p.get("pinName")
    return None


def supply_input_pins(view, net: str) -> list[dict]:
    """该网上的 IC 电源输入脚（VCC/VDD/VIN…），带位号与脚号。"""
    out: list[dict] = []
    for at in view.net_members(net):
        des, pin = (str(at).split(".", 1) + [""])[:2]
        comp = view.components.get(des)
        if not comp or not is_ic(des, comp):
            continue
        for p in comp.get("pins") or []:
            if str(p.get("pinNumber")) != pin:
                continue
            if pin_is_supply(p.get("pinName")):
                out.append({"designator": des, "pinNumber": pin,
                            "pinName": p.get("pinName"), "at": f"{des}.{pin}"})
    return out


def return_nets(view, net: str) -> list[str]:
    """该网负载 IC 的局部参考地集合（只保留**上下文里真实存在**的网）。

    ``VDD_DW`` 这类以 ``BATN`` 为返回的电源网，其去耦电容跨 ``VDD_DW-BATN``
    是正确设计；只用全局 ``GND`` 判会把它误判成缺去耦。全局地名单里那些
    本工程并不存在的名字（如 ``DGND``）必须剔除，否则「参考地唯一」永远不成立。
    """
    present = set(view.nets)
    found: set[str] = set(GROUND_NETS) & present
    for des in view.net_designators(net):
        comp = view.components.get(des) or {}
        if not is_ic(des, comp):
            continue
        on_net = {str(p.get("pinNumber")) for p in comp.get("pins") or []
                  if p.get("net") == net}
        if not on_net:
            continue
        for p in comp.get("pins") or []:
            pnet = p.get("net")
            if not pnet or pnet == net or str(pnet) not in present:
                continue
            if pin_is_return(p.get("pinName")) or str(pnet).upper() in GROUND_NETS:
                found.add(str(pnet))
    return sorted(found)


# ---------------------------------------------------------------- 电容事实

def capacitor_facts(view, net: str) -> list[dict]:
    """该网上每颗电容的端点、数值、单位与来源。"""
    out: list[dict] = []
    for des in view.net_designators(net):
        comp = view.components.get(des) or {}
        if not is_capacitor(comp):
            continue
        others = [str(p.get("net")) for p in comp.get("pins") or []
                  if p.get("net") and str(p.get("net")) != net]
        raw, src = cap_value_source(comp)
        nf, vsrc = capacitance_nf(raw)
        rating_raw = _prop(comp, "Voltage Rating", "ratedVoltage", "voltageRating")
        rating_v = parse_voltage_v(rating_raw)
        out.append({
            "ref": des,
            "model": comp.get("name") or comp.get("componentName"),
            "value": raw,
            "valueSource": src,
            "nF": None if nf is None else round(nf, 6),
            "nFSource": vsrc,
            "to": others,
            # R4-2：额定值必须真正解析出来，否则「全足够」时也会被当成
            # 缺 C?.ratingV（曾把三颗 10 V 电容全列成缺额定值）。
            "ratingV": rating_v,
            "ratingText": rating_raw,
            "ratingSource": ("property" if rating_v is not None else
                              ("unparsed-property" if rating_raw not in (None, "") else
                               "missing")),
        })
    return sorted(out, key=lambda c: c["ref"])


def screen_decoupling(view, net: str) -> dict:
    """网络级缺去耦筛查（10 nF~1000 nF，跨该网与局部参考地）。

    判据来自项目 SOP：**同一电源网**上至少一颗**单颗有效电容**落在窗口内，
    与地（含该网负载 IC 的局部返回地）之间。22 µF 的 bulk 不在窗口内。

    适用范围：只对**板内产生的电源轨**适用。连接器直接引入的输入网按
    :func:`screen_input_filter` 判（见 ``RULE_SCOPE``），这里返回
    ``not-applicable``，避免把合格的输入 bulk 误判成缺去耦。
    """
    refs = return_nets(view, net)
    caps = capacitor_facts(view, net)
    qualifying, in_window_wrong_ref, bulk, unknown, wrong_ref = [], [], [], [], []
    for c in caps:
        crosses_ref = [n for n in c["to"] if n in refs]
        item = {"ref": c["ref"], "nF": c["nF"], "to": c["to"]}
        if c["nF"] is None:
            unknown.append({**item, "why": "容值缺失或单位无法识别，不计入合格去耦"})
            continue
        if not (DECOUPLING_MIN_NF <= c["nF"] <= DECOUPLING_MAX_NF):
            bulk.append(item)
            continue
        if not crosses_ref:
            in_window_wrong_ref.append({**item, "why": "窗口内但未跨接该网与参考地"})
            continue
        qualifying.append({**item, "reference": crosses_ref})
    for at in view.net_members(net):
        des = str(at).split(".")[0]
        comp = view.components.get(des) or {}
        if not is_capacitor(comp):
            continue
        if not any(c["ref"] == des for c in caps):
            wrong_ref.append({"ref": des, "why": "该电容不跨接本网"})
    loads = supply_input_pins(view, net)
    connectors = [at for at in view.net_members(net)
                  if is_connector_pin(str(at).split(".")[0],
                                      view.components.get(str(at).split(".")[0]) or {})]
    # 是否电源轨只认**精确**命中的项目电源表或真实 IC 电源脚负载。
    # 不用 rail_voltage 的前缀模糊匹配：BATN（电池负极）会被 BAT 前缀误判成 4.2 V 轨。
    from .evidence_gate import RAIL_VOLTAGE_HINTS
    exact_rail = str(net).upper() in RAIL_VOLTAGE_HINTS
    is_rail = bool(loads) or (exact_rail and str(net).upper() not in GROUND_NETS)
    input_net = bool(connectors and loads)
    if not is_rail:
        # 信号网/地网不适用网络级去耦（CONT1 上的 10 nF 是控制脚旁路，不是电源去耦）
        conclusion, missing = "not-applicable", False
    elif input_net:
        conclusion, missing = "not-applicable", False
    elif loads and not qualifying:
        conclusion, missing = "missing", True
    elif qualifying:
        conclusion, missing = "present", False
    else:
        conclusion, missing = "not-applicable", False
    return {
        "rule": DECOUPLING_RULE,
        "scope": RULE_SCOPE,
        "screened": bool(is_rail and not input_net),
        "inputNetHandledByInputFilter": input_net,
        "referenceNets": refs,
        "supplyLoads": loads,
        "qualifying": qualifying,
        "bulkOnly": bulk,
        "wrongReference": in_window_wrong_ref + wrong_ref,
        "unknownValue": unknown,
        "missing": missing,
        "conclusion": conclusion,
    }


def screen_input_filter(view, net: str) -> dict:
    """输入滤波筛查：连接器引入、为 IC 电源输入脚供电、且网上无任何电容。"""
    connectors = [at for at in view.net_members(net)
                  if is_connector_pin(str(at).split(".")[0],
                                      view.components.get(str(at).split(".")[0]) or {})]
    loads = supply_input_pins(view, net)
    caps = capacitor_facts(view, net)
    applies = bool(connectors and loads)
    has_cap = bool(caps)
    return {
        "rule": INPUT_FILTER_RULE,
        "applies": applies,
        "connectorPins": connectors,
        "supplyLoads": loads,
        "capacitorCount": len(caps),
        "capacitors": [c["ref"] for c in caps],
        "hasAnyCapacitor": has_cap,
        "missing": bool(applies and not has_cap),
        "conclusion": "missing" if (applies and not has_cap) else
                      ("present" if applies else "not-applicable"),
    }


def screen_rating(view, net: str) -> dict:
    """耐压筛查：只核对**有证据**的额定值；未知时明确提示缺规格证据。

    证据只来自工程属性字段（``Voltage Rating``/``ratedVoltage``），
    **不从型号字符串或答案键推断**（任务书 08 §3.B.2）。
    """
    volts, vsrc = supply_voltage(view, net)
    caps = capacitor_facts(view, net)
    threshold = None if volts is None else round(volts * DERATING_FACTOR, 6)
    known, unknown = [], []
    for c in caps:
        v = parse_voltage_v(c["ratingText"])
        if v is None:
            unknown.append({"ref": c["ref"], "ratingV": None,
                            "why": "工程内无额定耐压字段，缺规格证据"})
            continue
        known.append({"ref": c["ref"], "ratingV": v,
                      "source": "component-property",
                      "thresholdV": threshold,
                      "sufficient": None if threshold is None else v >= threshold,
                      "calculation": (None if threshold is None else
                                      f"{v:g}V >= {DERATING_FACTOR:g} x {volts:g}V = {threshold:g}V")})
    low = [k for k in known if k["sufficient"] is False]
    if volts is None:
        conclusion = "unknown-rail"
    elif low:
        conclusion = "insufficient"
    elif known and all(k["sufficient"] for k in known) and not unknown:
        conclusion = "sufficient"
    elif known:
        conclusion = "partial"
    elif caps:
        conclusion = "evidence-missing"
    else:
        conclusion = "no-capacitors"
    return {
        "rule": RATING_RULE,
        "railVoltageV": volts,
        "railVoltageSource": vsrc,
        "deratingFactor": DERATING_FACTOR,
        "thresholdV": threshold,
        "known": known,
        "unknown": unknown,
        "insufficient": low,
        "conclusion": conclusion,
        "missingEvidence": [u["ref"] for u in unknown],
    }


def parse_voltage_v(value: Any) -> float | None:
    if value is None:
        return None
    m = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*v", str(value), re.I)
    return float(m.group(1)) if m else None


# ---------------------------------------------------------------- 跨压证据

def screen_domain(view, net: str) -> dict:
    """跨压证据：逐 IC 的供电域、方向提示与缺失字段。

    **只有两侧供电都已知、且存在驱动→接收方向证据时**才可能构成确认跨压；
    同域、缺域、方向不明的网络在此只列为风险或不足，供模型判断与报告分列。

    适用范围：只对**非电源、非地的信号网**适用。电源轨上的「跨域」是供电层级
    （如 VBUS→3V3 经 LDO），不是跨压直连，故返回 ``not-applicable``。
    """
    if str(net).upper() in GROUND_NETS:
        return {"applicable": False, "why": "地网络不参与跨压核对", "status": "not-applicable",
                "icDomains": {}, "distinctVolts": [], "icsWithoutDomain": [], "pins": {},
                "driverPins": [], "receiverPins": [], "knownSides": 0,
                "confirmedCrossVoltagePossible": False}
    if supply_input_pins(view, net) or _is_exact_rail(net):
        return {"applicable": False, "why": "电源轨属供电层级，不是信号跨压直连",
                "status": "not-applicable", "icDomains": {}, "distinctVolts": [],
                "icsWithoutDomain": [], "pins": {}, "driverPins": [],
                "receiverPins": [], "knownSides": 0,
                "confirmedCrossVoltagePossible": False}
    votes: dict[str, list[dict]] = {}
    unknown_ics: list[str] = []
    pins: dict[str, dict] = {}
    by_ic: dict[str, list[str]] = {}
    for at in sorted(view.net_members(net)):
        des, pin = (str(at).split(".", 1) + [""])[:2]
        comp = view.components.get(des)
        if not comp or not is_ic(des, comp):
            continue
        name = _pin_name(view, at)
        pins[at] = {"pinName": name, "directionHint": pin_direction_hint(name)}
        v, src = ic_supply_voltage(view, des)
        by_ic[des] = sorted(supply_nets_of(view, des))
        if v is None:
            unknown_ics.append(des)
            continue
        votes.setdefault(f"{v:g}", []).append({"at": at, "volts": v, "source": src})
    distinct = sorted({float(k) for k in votes})
    drivers = [at for at, p in pins.items() if p["directionHint"] == "driver-hint"]
    receivers = [at for at, p in pins.items() if p["directionHint"] == "receiver-hint"]
    # 已确认供电的**IC 个数**（不是电压档数）：同域两侧都已知才算证据齐备
    known_sides = len({des for entries in votes.values() for e in entries
                       for des in [e["at"].split(".", 1)[0]]})
    # R2-3：跨压必须按**同一对端点**比较驱动端与接收端的实际电压。
    # 低压驱动高压不是「高压驱动低压」，不能按后者确认；第三端也不得拼证。
    volt_at = {e["at"]: e["volts"] for entries in votes.values() for e in entries}
    directional_pairs: list[dict] = []
    for d_at in drivers:
        for r_at in receivers:
            dv, rv = volt_at.get(d_at), volt_at.get(r_at)
            if dv is None or rv is None:
                continue
            if dv > rv + 0.05:      # 高压驱动 → 低压接收：跨压成立方向
                directional_pairs.append({"driver": d_at, "receiver": r_at,
                                          "driverV": dv, "receiverV": rv,
                                          "direction": "high-to-low"})
            elif rv > dv + 0.05:    # 低压驱动 → 高压接收：不是过压风险
                directional_pairs.append({"driver": d_at, "receiver": r_at,
                                          "driverV": dv, "receiverV": rv,
                                          "direction": "low-to-high"})
            else:
                directional_pairs.append({"driver": d_at, "receiver": r_at,
                                          "driverV": dv, "receiverV": rv,
                                          "direction": "equal"})
    high_to_low = [p for p in directional_pairs if p["direction"] == "high-to-low"]
    if known_sides < 2:
        status = "insufficient-domains"
    elif len(distinct) == 1:
        status = "same-domain"
    elif high_to_low:
        status = "distinct-domains-directional"
    elif drivers and receivers and directional_pairs:
        # 有方向对但都不是「高压驱动低压」：可能是低压驱动高压或等压
        status = "distinct-domains-wrong-direction"
    else:
        status = "distinct-domains-direction-unknown"
    return {
        "applicable": True,
        "icDomains": votes,
        "byIC": by_ic,
        "distinctVolts": distinct,
        "icsWithoutDomain": sorted(set(unknown_ics)),
        "pins": pins,
        "driverPins": drivers,
        "receiverPins": receivers,
        "directionalPairs": directional_pairs,
        "highToLowPairs": high_to_low,
        "knownSides": known_sides,
        "status": status,
        "confirmedCrossVoltagePossible": status == "distinct-domains-directional",
    }


def supply_nets_of(view, designator: str) -> list[str]:
    """某 IC 的全部电源脚所在网名（供「共享供电唯一」判定）。"""
    comp = view.components.get(designator) or {}
    out: set[str] = set()
    for p in comp.get("pins") or []:
        pnet = p.get("net")
        if pnet and pin_is_supply(p.get("pinName")):
            out.add(str(pnet))
    return sorted(out)


def _is_exact_rail(net: str) -> bool:
    """是否**精确**命中项目电源表（不做前缀模糊匹配）。"""
    from .evidence_gate import RAIL_VOLTAGE_HINTS
    up = str(net or "").upper()
    return up in RAIL_VOLTAGE_HINTS and up not in GROUND_NETS


def ic_supply_voltage(view, designator: str) -> tuple[float | None, str]:
    """某个 IC 的供电域：优先取其电源脚所在网的标称电压。"""
    comp = view.components.get(designator) or {}
    seen: list[tuple[float, str]] = []
    for p in comp.get("pins") or []:
        pnet = p.get("net")
        if not pnet or not pin_is_supply(p.get("pinName")):
            continue
        v, src = supply_voltage(view, str(pnet))
        if v is not None:
            seen.append((v, f"{pnet}:{src}"))
    if not seen:
        return None, "missing"
    vals = {v for v, _ in seen}
    if len(vals) > 1:
        return None, "conflict"
    return seen[0][0], seen[0][1]


# ---------------------------------------------------------------- 事实卡片

def net_facts(view, net: str) -> dict:
    """一网一份通用事实卡片（供模型与报告共用，单位与来源齐全）。"""
    pins, resistors = {}, []
    for at in sorted(view.net_members(net)):
        des, pin = (str(at).split(".", 1) + [""])[:2]
        comp = view.components.get(des) or {}
        p, = [q for q in view.pins_of(des) if str(q.get("pinNumber")) == pin] or [None]
        pins[at] = None if p is None else p.get("pinName")
        if p is not None and p.get("net") != net:
            raise ValueError("netlist mismatch")
        if is_resistor(comp):
            ohms, src = resistance_ohms(comp)
            others = [q.get("net") for q in comp.get("pins") or [] if q is not p]
            resistors.append({"ref": des, "ohms": ohms, "ohmsSource": src,
                              "value": cap_value_source(comp)[0], "other": others})
    caps = capacitor_facts(view, net)
    volts, vsrc = supply_voltage(view, net)
    missing: list[str] = []
    for c in caps:
        if c["nF"] is None:
            missing.append(f"{c['ref']}.capacitance")
        if c["ratingV"] is None:
            missing.append(f"{c['ref']}.ratingV")
    for r in resistors:
        if r["ohms"] is None:
            missing.append(f"{r['ref']}.ohms")
    if volts is None:
        missing.append(f"{net}.railVoltageV")
    domain = screen_domain(view, net)
    card = {
        "net": net,
        "pins": pins,
        "pinCount": len(pins),
        "railVoltageV": volts,
        "railVoltageSource": vsrc,
        "groundNets": sorted(set(view.nets) & set(GROUND_NETS)),
        "returnNets": return_nets(view, net),
        "supplyPins": [x["at"] for x in supply_input_pins(view, net)],
        "capacitors": caps,
        "resistors": resistors,
        "resistorCount": str(len(resistors)),
        "domains": {"byIC": domain["byIC"] if domain.get("applicable") else {},
                    "voltsByIC": domain["icDomains"],
                    "distinctVolts": domain["distinctVolts"],
                    "icsWithoutDomain": domain["icsWithoutDomain"],
                    "status": domain["status"],
                    "directionHints": {at: p["directionHint"]
                                       for at, p in (domain.get("pins") or {}).items()}},
        "missingFields": missing,
    }
    return card


def inference_facts(view, net: str) -> dict:
    """给模型的**纯事实**卡片：只有原始/可核查事实、单位、端点与通用门槛。

    与 :func:`screening` 的区别（08_audit_R1 R1-3）
        ``screening`` 里带有 ``missing``、``conclusion``、
        ``confirmedCrossVoltagePossible`` 等**规则裁决**。把它们放进模型请求，
        等于把答案先告诉模型，成绩只能算「规则辅助」。因此推理路径只使用本函数：
        它给出同一批可核查事实（容值、容值来源、参考地、电源脚、逐 IC 供电域、
        方向提示、缺失字段），但**不含任何结论性字段**。

    保留的通用门槛只有项目阈值本身（去耦 10–1000 nF、降额 1.5×、上拉 4700 Ω），
    这些是协议常量，不是对某个样本的判定。
    """
    card = net_facts(view, net)
    dec = screen_decoupling(view, net)
    inp = screen_input_filter(view, net)
    rating = screen_rating(view, net)
    domain = screen_domain(view, net)
    facts = {
        "net": net,
        "pins": card["pins"],
        "pinCount": card["pinCount"],
        # 本网上有几个 IC 引脚：跨压需要「两侧 IC」，只有连接器+无源件的网
        # （如 CC1/CC2 上的 J1 + 5.1k 下拉）根本不存在驱动/接收对，
        # 模型据此应给 NA，而不是猜一个风险。
        "icPins": sorted(at for at in card["pins"]
                         if is_ic(str(at).split(".")[0],
                                  view.components.get(str(at).split(".")[0]) or {})),
        "railVoltageV": card["railVoltageV"],
        "railVoltageSource": card["railVoltageSource"],
        "returnNets": card["returnNets"],
        "supplyPins": card["supplyPins"],
        "capacitors": card["capacitors"],
        "resistors": card["resistors"],
        "resistorCount": card["resistorCount"],
        # 只保留域的**事实**（哪些 IC 接哪些电源网）；去掉 status 这类规则裁决
        "domains": {k: v for k, v in (card.get("domains") or {}).items()
                    if k != "status"},
        "missingFields": card["missingFields"],
        # —— 事实性窗口与门槛（常量，不含对样本的判定）——
        "thresholds": {
            "decouplingWindowNF": [DECOUPLING_MIN_NF, DECOUPLING_MAX_NF],
            "deratingFactor": DERATING_FACTOR,
            "pullupPolicyOhms": PULLUP_POLICY_OHMS,
            "pullupRangeOhms": list(PULLUP_RANGE_OHMS),
        },
        # —— 去耦：只给「每颗电容是否落在窗口内」这一**可核查分类**，
        #    不给 missing/conclusion；判断由模型做。——
        "capacitorScreening": {
            "referenceNets": dec["referenceNets"],
            "supplyLoads": dec["supplyLoads"],
            "perCapacitor": _per_capacitor_classification(view, net, dec),
            "isConnectorInputNet": dec["inputNetHandledByInputFilter"],
            "inputFilter": {
                "connectorPins": inp["connectorPins"],
                "supplyLoads": inp["supplyLoads"],
                "capacitorCount": inp["capacitorCount"],
            },
        },
        # —— 耐压：逐颗给 rated/threshold，不给 sufficient/conclusion ——
        "ratingEvidence": {
            "railVoltageV": rating["railVoltageV"],
            "thresholdV": rating["thresholdV"],
            "perCapacitor": [
                {"ref": k["ref"], "ratingV": k["ratingV"],
                 "ratingSource": k.get("source"),
                 "thresholdV": k.get("thresholdV")}
                for k in rating["known"]
            ] + [
                {"ref": u["ref"], "ratingV": None, "ratingSource": "missing",
                 "thresholdV": rating["thresholdV"]}
                for u in rating["unknown"]
            ],
        },
        # —— 跨压：给域与方向提示，不给 status/confirmed ——
        "domainEvidence": {
            "byIC": domain.get("byIC") or {},
            "voltsByIC": domain.get("icDomains") or {},
            "icsWithoutDomain": domain.get("icsWithoutDomain") or [],
            "pins": domain.get("pins") or {},
            "applicable": domain.get("applicable"),
        },
    }
    return facts


def _per_capacitor_classification(view, net: str, dec: dict) -> list[dict]:
    """逐颗列出电容的容值、是否在窗口内、是否跨参考地——只陈述分类，不判定去耦。"""
    out: list[dict] = []
    refs = set(dec.get("referenceNets") or [])
    for cap in capacitor_facts(view, net):
        nf = cap["nF"]
        crosses = sorted(refs & set(cap["to"]))
        out.append({
            "ref": cap["ref"],
            "nF": nf,
            "nFSource": cap["nFSource"],
            "to": cap["to"],
            "withinWindow": (None if nf is None else
                             DECOUPLING_MIN_NF <= nf <= DECOUPLING_MAX_NF),
            "crossesReturnNet": crosses,
        })
    return out


def screening(view, net: str) -> dict:
    """规则筛查通道（与模型判断分列，不计模型命中）。"""
    card = net_facts(view, net)
    out = {
        "net": net,
        "railVoltageV": card["railVoltageV"],
        "decoupling": screen_decoupling(view, net),
        "inputFilter": screen_input_filter(view, net),
        "rating": screen_rating(view, net),
        "domain": screen_domain(view, net),
    }
    return out
