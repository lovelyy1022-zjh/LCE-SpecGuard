# -*- coding: utf-8 -*-
"""证据绑定与写入策略闸门（任务书 06 §3.2.3、§3.2.4、§3.2.5）。

职责边界
    模型**只**提出「发现 + 对象 + 依据 + 修复意图」。本模块在**现场拓扑**上复核
    依据，再决定放行还是拒绝，并把放行项编译成执行器可用的 operations 与
    semantic_targets。模型不能自定通过条件，也不能绕过本闸门直接改图。

本模块不做的事
    - 不调用模型、不读用例真值/答案键、不写工程文件；
    - 不自行判断「模型说的对不对」——只核对「依据在现场是否成立」；
    - 不授予写权限给 ``autoFixable`` 之类的用例字段（任务书 06 §3.1.1 明确：
      Case 2 的 autoFixable 旧字段不能授予写权限）。

放行的硬条件（全部满足才放行）
    1. 操作类型属于 ``SUPPORTED_OPS``（仅 add_pullup / add_decoupling）；
    2. 目标网络在**现场上下文**里存在，且成员非空；
    3. 依据可复核：上拉要证明「网络上有开漏/总线负载且当前无合格上拉通路」；
       去耦要证明「网络上有 IC 电源负载且当前无合格去耦电容」；
    4. 参数在项目筛查区间内；
    5. 无重复（同一网络同一类型只放行一条）；
    6. 无额外操作、无未支持操作、无权限不足。
"""
from __future__ import annotations

import re
from typing import Any

#: 本轮 Agent 允许的写操作白名单（任务书 06 §3.2.4）
SUPPORTED_OPS = ("add_pullup", "add_decoupling")

#: 项目筛查契约（与 SKILL.md / semantic_verification 保持一致）
PULLUP_MIN_OHMS = 1000.0
PULLUP_MAX_OHMS = 10000.0
DECOUPLING_MIN_UF = 0.01
DECOUPLING_MAX_UF = 1.0
VOLTAGE_DERATING_FACTOR = 1.5

#: 电源网络标称电压（按网络名推断，与 SKILL.md 表格一致）
RAIL_VOLTAGE_HINTS = {
    "VBUS": 5.0, "VIN": 5.0, "5V": 5.0, "USB5V": 5.0,
    "3V3": 3.3, "3.3V": 3.3, "VCC": 3.3, "VDD": 3.3, "VDDIO": 3.3,
    "12V": 12.0, "VBAT": 4.2, "BAT": 4.2,
}

#: 开漏/总线网络的名称特征（用于上拉依据复核）
OPEN_DRAIN_HINTS = ("I2C", "SCL", "SDA", "SMbus", "SMB", "CC1", "CC2", "RESET", "INT", "ALERT")

#: 地网络名
GROUND_NETS = ("GND", "AGND", "DGND", "VSS", "0V")


# ------------------------------------------------------------------ 解析工具

def parse_ohms(value: Any) -> float | None:
    if value is None:
        return None
    s = str(value).strip().lower().replace("ω", "").replace("Ω".lower(), "").replace(" ", "")
    s = s.replace("ohm", "").replace("Ω", "")
    m = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*(k|m|g|r)?", s)
    if not m:
        return None
    mult = {"r": 1.0, None: 1.0, "k": 1e3, "m": 1e6, "g": 1e9}[m.group(2)]
    return float(m.group(1)) * mult


def parse_farads_uf(value: Any) -> float | None:
    if value is None:
        return None
    s = str(value).strip().lower()
    for unit, mult in (("nf", 1e-3), ("uf", 1.0), ("µf", 1.0), ("μf", 1.0),
                       ("pf", 1e-6), ("mf", 1e3)):
        if s.endswith(unit):
            try:
                return float(s[: -len(unit)]) * mult
            except ValueError:
                return None
    return None


def parse_volts(value: Any) -> float | None:
    if value is None:
        return None
    m = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*v", str(value), re.I)
    return float(m.group(1)) if m else None


def _prop(comp: dict, *names: str) -> Any:
    """从组件视图里按多个可能字段取值（快照/回读结构不完全一致）。"""
    props = comp.get("otherProperty") or {}
    for n in names:
        if n in props and props[n] not in (None, ""):
            return props[n]
    for n in names:
        if comp.get(n) not in (None, ""):
            return comp.get(n)
    return None


def is_resistor(comp: dict) -> bool:
    fp = str(comp.get("footprint") or "").upper()
    name = str(comp.get("name") or comp.get("componentName") or "").upper()
    if fp.startswith("R"):
        return True
    if "WAF" in name:
        return True
    return False


#: 连接器/端子类**封装**前缀：``CONN-TH_XH2.54-2P`` 这类封装以 ``C`` 开头，
#: 若只按「C 开头即电容」判，XH2.54 插座会被当成电容，进而污染去耦与耐压筛查。
_CONNECTOR_FOOTPRINT_PREFIXES = ("CONN", "USB", "HEADER", "TERM", "SOCKET", "PLUG")
_CONNECTOR_NAME_HINTS = ("插座", "连接器", "端子", "CONN", "HEADER", "SOCKET", "PLUG")


def is_capacitor(comp: dict) -> bool:
    fp = str(comp.get("footprint") or "").upper()
    name = str(comp.get("name") or comp.get("componentName") or "").upper()
    # 先排除连接器/端子：它们的封装或名称以 C 开头但不是电容
    if fp.startswith(_CONNECTOR_FOOTPRINT_PREFIXES) or any(
            h in name for h in _CONNECTOR_NAME_HINTS):
        return False
    if fp.startswith("C"):
        return True
    return parse_farads_uf(_prop(comp, "Value", "value")) is not None


#: 连接器/端子/测试点类位号前缀：不是 IC，不能当作去耦负载
CONNECTOR_DESIGNATOR_PREFIXES = ("J", "CN", "P", "TP", "BT", "SW", "F")


def is_connector(designator: str, comp: dict | None = None) -> bool:
    """判连接器/端子：位号前缀 + 名称/封装特征。"""
    des = str(designator or "").upper()
    if des and des[0] in CONNECTOR_DESIGNATOR_PREFIXES:
        # R/C/D/L 等两脚件前缀不在上表，前缀命中即为连接器/端子类
        return True
    blob = " ".join(str((comp or {}).get(k) or "") for k in
                    ("name", "componentName", "footprint")).upper()
    return any(h in blob for h in ("TYPE-C", "USB", "HEADER", "CONN", "TERMINAL",
                                   "XH2.54", "SOCKET", "PLUG"))


def is_ic(designator: str, comp: dict) -> bool:
    """判 IC：多引脚、非两脚无源件、非连接器。"""
    if is_connector(designator, comp):
        return False
    pins = comp.get("pins") or []
    if len(pins) < 3:
        return False
    return not (is_resistor(comp) or is_capacitor(comp))


# ------------------------------------------------------------------ 上下文视图

class ContextView:
    """对一份电气上下文快照（或实时 extract_electrical_context 结果）的只读视图。"""

    def __init__(self, ctx: dict) -> None:
        self.ctx = ctx or {}
        self.components: dict[str, dict] = {}
        for c in self.ctx.get("components") or []:
            des = c.get("designator")
            if des:
                self.components[des] = c
        self.nets: dict[str, list[str]] = {}
        for n in self.ctx.get("nets") or []:
            name = n.get("net")
            if name:
                self.nets[name] = list(n.get("pins") or [])

    # -- 基本查询 --------------------------------------------------
    def has_net(self, net: str) -> bool:
        return net in self.nets

    def net_members(self, net: str) -> list[str]:
        return list(self.nets.get(net) or [])

    def net_designators(self, net: str) -> list[str]:
        out: list[str] = []
        for pin in self.net_members(net):
            des = str(pin).split(".")[0]
            if des and des not in out:
                out.append(des)
        return out

    def pin_net(self, designator: str, pin: str) -> str | None:
        comp = self.components.get(designator)
        if not comp:
            return None
        for p in comp.get("pins") or []:
            if str(p.get("pinNumber")) == str(pin):
                return p.get("net")
        return None

    def pins_of(self, designator: str) -> list[dict]:
        return list((self.components.get(designator) or {}).get("pins") or [])

    # -- 依据复核 --------------------------------------------------
    def resistors_bridging(self, net: str, supply: str,
                           lo: float = PULLUP_MIN_OHMS, hi: float = PULLUP_MAX_OHMS) -> list[dict]:
        """列出跨接 net↔supply 且阻值合格的两脚电阻（即已存在的合格上拉）。"""
        found: list[dict] = []
        for des in self.net_designators(net):
            comp = self.components.get(des) or {}
            if not is_resistor(comp):
                continue
            nets = {str(p.get("net")) for p in comp.get("pins") or [] if p.get("net")}
            if net in nets and supply in nets:
                ohms = parse_ohms(_prop(comp, "Value", "value"))
                found.append({"designator": des, "ohms": ohms,
                              "qualifies": ohms is not None and lo <= ohms <= hi})
        return found

    def caps_bridging(self, net: str, ground: str = "GND",
                      lo: float = DECOUPLING_MIN_UF, hi: float = DECOUPLING_MAX_UF) -> list[dict]:
        """列出跨接 net↔ground 且容值落在去耦筛查区间的电容。"""
        found: list[dict] = []
        for des in self.net_designators(net):
            comp = self.components.get(des) or {}
            if not is_capacitor(comp):
                continue
            nets = {str(p.get("net")) for p in comp.get("pins") or [] if p.get("net")}
            if net in nets and ground in nets:
                uf = parse_farads_uf(_prop(comp, "Value", "value"))
                found.append({"designator": des, "uf": uf,
                              "qualifies": uf is not None and lo <= uf <= hi})
        return found

    def all_caps_on(self, net: str) -> list[dict]:
        out: list[dict] = []
        for des in self.net_designators(net):
            comp = self.components.get(des) or {}
            if is_capacitor(comp):
                out.append({"designator": des,
                            "value": _prop(comp, "Value", "value"),
                            "pins": [{"pin": p.get("pinNumber"), "net": p.get("net")}
                                     for p in comp.get("pins") or []]})
        return out

    def ic_power_loads(self, net: str, ground: str = "GND") -> list[dict]:
        """列出该网络上作为「负载」的 IC 电源脚（排除地、排除无源件）。"""
        loads: list[dict] = []
        for des in self.net_designators(net):
            comp = self.components.get(des) or {}
            if not is_ic(des, comp):
                continue
            for p in comp.get("pins") or []:
                if p.get("net") != net:
                    continue
                loads.append({"designator": des, "pinNumber": str(p.get("pinNumber")),
                              "pinName": p.get("pinName")})
        return loads

    def non_ground_members(self, net: str) -> list[str]:
        return [p for p in self.net_members(net)
                if str(p).split(".")[0] not in GROUND_NETS]

    def net_domain_votes(self, net: str) -> dict:
        """收集该信号网上各 IC 的供电域票数（含来源，供审计复核）。

        返回 ``{"votes": {伏特: [来源...]}, "distinct": [...], "conflict": bool}``。
        """
        votes: dict[float, list[str]] = {}
        for des in self.net_designators(net):
            comp = self.components.get(des) or {}
            if not is_ic(des, comp):
                continue
            for p in comp.get("pins") or []:
                pnet = p.get("net")
                if not pnet or pnet == net:
                    continue
                if not is_rail_name(pnet):
                    continue
                v = rail_voltage(pnet)
                if v is not None:
                    votes.setdefault(v, []).append(f"{des}.{p.get('pinNumber')}@{pnet}")
        distinct = sorted(votes)
        return {"votes": votes, "distinct": distinct,
                "conflict": len(distinct) > 1}

    def net_domain_voltage(self, net: str) -> float | None:
        """从该网络上的 IC 器件反推供电域电压。

        任务书 06 R2 整改 4：**证据冲突时不再按多数票取一个值**。
        实测反例：把 U3 的 VDDIO 改到 VBUS、其余 MCU 仍在 3V3 时，
        多数票仍是 3.3V，于是上拉被放行。现在只要票面出现多个不同电压，
        就返回 None（域不明），由闸门转人工，而不是挑一个"赢"的。
        """
        info = self.net_domain_votes(net)
        if info["conflict"] or not info["distinct"]:
            return None
        return info["distinct"][0]


def rail_voltage(net: str) -> float | None:
    """按网络名推断标称电压；未知返回 None（不猜）。"""
    upper = str(net or "").upper()
    if upper in RAIL_VOLTAGE_HINTS:
        return RAIL_VOLTAGE_HINTS[upper]
    for key, v in RAIL_VOLTAGE_HINTS.items():
        if upper.startswith(key):
            return v
    return None


def is_rail_name(net: str) -> bool:
    """是否是电源轨命名（地不算）。"""
    upper = str(net or "").upper()
    if not upper or upper in GROUND_NETS:
        return False
    return (upper in RAIL_VOLTAGE_HINTS
            or upper.startswith(("VCC", "VDD", "3V", "5V", "12V", "VBUS", "VBAT",
                                 "VIN", "AVDD", "DVDD")))


#: 项目上拉标准值（SKILL 第 3 步：I2C/开漏总线用 4.7k）。
#: 容差只用于吸收单位换算/书写误差，**不是**电阻选值容差——
#: 4.7k 与 5.1k 都是 E24 标准值，但项目策略指定 4.7k，5.1k 不满足策略。
#: 实测反例：5.1k 冒充 4.7k，若按 ±10% 会被放行（5100/4700≈1.085）。
PROJECT_PULLUP_OHMS = 4700.0
PROJECT_PULLUP_TOLERANCE = 0.01


# ------------------------------------------------------------------ 闸门结果

class GateDecision(dict):
    """闸门判定：``allowed`` + 理由 + 编译产物。"""

    @property
    def allowed(self) -> bool:
        return bool(self.get("allowed"))


def _reject(reason: str, **extra: Any) -> dict:
    return {"allowed": False, "reason": reason, **extra}


class _Checklist:
    """把每一步复核记进同一个列表，便于验收方逐项回看依据。"""

    def __init__(self) -> None:
        self.items: list[dict] = []

    def __call__(self, name: str, ok: bool, detail: Any = None) -> bool:
        self.items.append({"check": name, "ok": bool(ok), "detail": detail})
        return bool(ok)


# ------------------------------------------------------------------ 主闸门

def evaluate_proposal(proposal: dict, ctx: ContextView, *,
                      allow_write: bool = True,
                      expected_targets: int | None = None) -> dict:
    """核对模型提出的一条修复意图，返回放行/拒绝判定。

    ``proposal`` 形如::

        {"op": "add_pullup", "at": "U2.42", "net": "I2C_SCL", "to": "3V3",
         "value": "4.7k", "findingId": "F1", "evidence": "...", "reason": "..."}

    返回（放行时）::

        {"allowed": True, "operation": {...}, "semanticTarget": {...},
         "binding": {...}, "checks": [...]}
    """
    checklist = _Checklist()
    check = checklist
    checks = checklist.items

    if not isinstance(proposal, dict):
        return _reject("提案必须是对象", checks=checks)

    if not allow_write:
        return _reject("本次运行未授予写权限（默认只读）", checks=checks)

    op = proposal.get("op")
    if op not in SUPPORTED_OPS:
        return _reject(f"不支持的操作 {op!r}；本轮仅允许 {list(SUPPORTED_OPS)}",
                       checks=checks, op=op)

    finding_id = proposal.get("findingId") or proposal.get("finding_id")
    if not finding_id:
        return _reject("提案缺少 findingId：每项动作必须绑定一条发现", checks=checks)

    net = (proposal.get("net") or "").strip()
    net_declared = "net" in proposal
    # ---- 任务书 06 整改 P0：锚点必须存在且可解析（禁止空锚点）----
    at = str(proposal.get("at") or "").strip()
    if not at:
        return _reject("提案缺锚点（at 为空）：修复必须有明确的落地引脚", checks=checks)
    if "." not in at:
        return _reject(f"锚点 {at!r} 不是『位号.引脚』格式，无法核对现场", checks=checks)
    des_a, pin_a = at.split(".", 1)
    if not des_a or not pin_a:
        return _reject(f"锚点 {at!r} 位号或引脚为空", checks=checks)
    if des_a not in ctx.components:
        return _reject(f"锚点器件 {des_a!r} 不在现场上下文中", checks=checks)
    anchor_net = ctx.pin_net(des_a, pin_a)
    if anchor_net is None:
        return _reject(f"锚点引脚 {at!r} 在上下文中不存在（无此引脚或未连接）", checks=checks)
    if not check("anchor_resolved", True, {"at": at, "net": anchor_net}):
        return _reject("锚点无法解析", checks=checks)

    if not net:
        if net_declared:
            # 显式写了 net 却是空值：这是「缺目标」，必须拒绝。
            # 不静默用 at 反查来补——那等于替模型决定目标网络。
            return _reject("提案的目标网络为空（缺目标），拒绝写入", checks=checks)
        # 完全没写 net 字段时，才允许用 at 的引脚反查（便捷路径，仍须反查成功）
        net = anchor_net or ""
        if not net:
            return _reject("提案缺目标网络，且锚点引脚未连接任何网络", checks=checks)
    else:
        # 显式给了 net，但它与 at 引脚实际所属网络不一致时，必须拒绝：
        # 否则「上拉接到 A 网、却声称修复 B 网」这类错接会被放行。
        if anchor_net != net:
            return _reject(f"目标网络 {net!r} 与锚点引脚 {at} 实际所属网络 "
                           f"{anchor_net!r} 不一致（错接网）", checks=checks, net=net)

    if not check("net_exists", ctx.has_net(net), {"net": net,
                                                  "knownNets": sorted(ctx.nets)[:40]}):
        return _reject(f"目标网络 {net!r} 不在现场上下文中", checks=checks, net=net)

    members = ctx.net_members(net)
    if not check("net_non_empty", bool(members), {"net": net, "memberCount": len(members)}):
        return _reject(f"目标网络 {net!r} 成员为空，无法作为修复依据", checks=checks, net=net)

    if op == "add_pullup":
        return _gate_pullup(proposal, ctx, net, finding_id, checks)
    return _gate_decoupling(proposal, ctx, net, finding_id, checks)


def _gate_pullup(proposal: dict, ctx: ContextView, net: str,
                 finding_id: str, checks: list[dict]) -> dict:
    check = _Checklist()
    check.items = checks
    supply = (proposal.get("to") or proposal.get("supplyNet") or "").strip()
    if not supply:
        return _reject("add_pullup 缺上拉目标电源网络（to）", checks=checks, net=net)
    if not _is_rail(supply):
        return _reject(f"上拉目标 {supply!r} 不是可识别的电源网络", checks=checks, net=net)
    if supply == net:
        return _reject("上拉目标与目标网络相同", checks=checks, net=net)
    if not ctx.has_net(supply):
        return _reject(f"上拉目标网络 {supply!r} 不在现场上下文中", checks=checks, net=net)
    # ---- 任务书 06 整改 P0：供电必须与目标网同电源域 ----
    # 实测反例：给 3V3 域总线加"上拉到 VBUS(5V)"，会把 3.3V 逻辑拉到 5V。
    # 信号网通常没有可识别电压，需从其 IC 负载的供电域反推。
    domain_info = ctx.net_domain_votes(net)
    net_v, sup_v = rail_voltage(net) or ctx.net_domain_voltage(net), rail_voltage(supply)
    # 任务书 06 R2 整改 4：供电域证据冲突 -> 转人工，不靠多数票放行
    if domain_info["conflict"]:
        return _reject(
            f"目标网 {net!r} 的供电域证据冲突（出现多个电压 "
            f"{domain_info['distinct']}，来源 {domain_info['votes']}），"
            f"不能仅凭多数票确认安全，转人工复核",
            checks=checks, net=net, manualReview=True,
            domainVotes=domain_info)
    check("domain_unambiguous", True,
          {"net": net, "distinct": domain_info["distinct"]})
    if net_v is not None and sup_v is not None and abs(net_v - sup_v) > 0.05:
        return _reject(f"供电 {supply!r}({sup_v}V) 与目标网 {net!r}({net_v}V) 跨电压域，"
                       f"不能作为上拉电源", checks=checks, net=net)
    check("same_power_domain", True, {"net": net, "supply": supply,
                                      "netV": net_v, "supplyV": sup_v})

    value = proposal.get("value")
    ohms = parse_ohms(value)
    if ohms is None:
        return _reject(f"上拉阻值无法解析: {value!r}", checks=checks, net=net)
    if not (PULLUP_MIN_OHMS <= ohms <= PULLUP_MAX_OHMS):
        return _reject(f"上拉阻值 {ohms:g}Ω 不在项目区间 "
                       f"[{PULLUP_MIN_OHMS:g}, {PULLUP_MAX_OHMS:g}]Ω", checks=checks, net=net)
    # ---- 任务书 06 整改 P0：阻值必须符合项目策略，不能是"区间内任意值" ----
    # 实测反例：用 5.1k 冒充 4.7k 仍被放行。项目 SOP 规定开漏总线用 4.7k，
    # 这里按 ±10% 判定；不匹配即拒绝，避免"随便给个合法区间值就算过"。
    lo_ok = PROJECT_PULLUP_OHMS * (1 - PROJECT_PULLUP_TOLERANCE)
    hi_ok = PROJECT_PULLUP_OHMS * (1 + PROJECT_PULLUP_TOLERANCE)
    if not (lo_ok <= ohms <= hi_ok):
        return _reject(f"上拉阻值 {ohms:g}Ω 不符合项目策略"
                       f"（开漏总线标准 {PROJECT_PULLUP_OHMS:g}Ω ±{PROJECT_PULLUP_TOLERANCE:.0%}，"
                       f"允许 {lo_ok:.0f}~{hi_ok:.0f}Ω）", checks=checks, net=net)
    check("pullup_matches_policy", True, {"ohms": ohms,
                                          "policyOhms": PROJECT_PULLUP_OHMS})

    # 依据①：上拉对象必须是**信号网**，不能是电源轨或地。
    # 实测教训（2026-12-15 真实副本）：小模型曾提出「给 3V3 加 4.7k 上拉到 VBUS」，
    # 若闸门只要求「网上有 IC 引脚」就会放行这种把电源轨当总线的错误提案。
    if not check("not_power_rail", not _is_rail(net) and not _is_ground(net),
                 {"net": net}):
        return _reject(f"网络 {net!r} 是电源/地轨，不是开漏信号网，不能作为上拉对象",
                       checks=checks, net=net)

    # 依据②：该网络必须是开漏/总线性质（否则不是「缺上拉」）
    open_drain = any(h.upper() in net.upper() for h in OPEN_DRAIN_HINTS)
    if not check("open_drain_net", open_drain, {"net": net,
                                                "hints": list(OPEN_DRAIN_HINTS)}):
        return _reject(f"网络 {net!r} 命名不表明开漏/总线性质，缺少「缺上拉」依据；"
                       f"仅凭拓扑无法证明需要上拉", checks=checks, net=net)

    # 依据③：网络上必须有非地的有源负载（IC 引脚），否则不是总线
    load_pins = [p for p in ctx.net_members(net)
                 if str(p).split(".")[0] not in GROUND_NETS
                 and is_ic(str(p).split(".")[0],
                           ctx.components.get(str(p).split(".")[0]) or {})]
    if not check("ic_loads_on_bus", bool(load_pins),
                 {"net": net, "loadPins": load_pins}):
        return _reject(f"网络 {net!r} 无 IC 负载引脚，不能认定为开漏总线", checks=checks, net=net)

    # 依据④：当前不存在合格上拉（否则不是缺陷）
    existing = ctx.resistors_bridging(net, supply)
    qualifying = [r for r in existing if r.get("qualifies")]
    if not check("no_existing_qualifying_pullup", not qualifying,
                 {"net": net, "supply": supply, "existing": existing}):
        return _reject(f"网络 {net!r} 到 {supply!r} 已存在合格上拉 "
                       f"{[r['designator'] for r in qualifying]}，非可修复缺陷",
                       checks=checks, net=net)

    operation = {"op": "add_pullup", "at": proposal.get("at"), "net": net,
                 "to": supply, "value": value}
    target = {"targetId": f"missing_pullup:{net}", "category": "missing_pullup",
              "net": net, "supplyNet": supply,
              "resistanceOhms": {"min": PULLUP_MIN_OHMS, "max": PULLUP_MAX_OHMS},
              "expectedValue": value}
    return _accept(operation, target, proposal, net, finding_id, checks,
                   kind="add_pullup", loads=load_pins)


def _gate_decoupling(proposal: dict, ctx: ContextView, net: str,
                     finding_id: str, checks: list[dict]) -> dict:
    check = _Checklist()
    check.items = checks
    ground = (proposal.get("to") or proposal.get("groundNet") or "GND").strip()
    if not _is_ground(ground):
        return _reject(f"去耦目标 {ground!r} 不是可识别的地网络", checks=checks, net=net)
    if not ctx.has_net(ground):
        return _reject(f"地网络 {ground!r} 不在现场上下文中", checks=checks, net=net)

    value = proposal.get("value")
    uf = parse_farads_uf(value)
    if uf is None:
        return _reject(f"去耦容值无法解析: {value!r}", checks=checks, net=net)
    if not (DECOUPLING_MIN_UF <= uf <= DECOUPLING_MAX_UF):
        return _reject(f"去耦容值 {uf:g}µF 不在筛查区间 "
                       f"[{DECOUPLING_MIN_UF:g}, {DECOUPLING_MAX_UF:g}]µF", checks=checks, net=net)

    # 依据①：去耦对象必须是电源网，不能是地或普通信号网
    if not check("is_power_rail", _is_rail(net), {"net": net}):
        return _reject(f"网络 {net!r} 不是可识别的电源轨，去耦不适用", checks=checks, net=net)

    # 依据②：网络上必须有 IC 电源负载
    loads = ctx.ic_power_loads(net, ground)
    if not check("ic_power_loads", bool(loads), {"net": net, "loads": loads}):
        return _reject(f"网络 {net!r} 上没有 IC 电源负载，不是去耦适用对象",
                       checks=checks, net=net)

    # 依据③：当前无合格去耦（网络级判据）
    caps = ctx.caps_bridging(net, ground)
    qualifying = [c for c in caps if c.get("qualifies")]
    if not check("no_existing_qualifying_decoupling", not qualifying,
                 {"net": net, "ground": ground,
                  "capsOnNet": ctx.all_caps_on(net), "qualifying": qualifying}):
        return _reject(f"网络 {net!r} 已有合格去耦 {[c['designator'] for c in qualifying]}，"
                       f"非可修复缺陷", checks=checks, net=net)

    operation = {"op": "add_decoupling", "at": proposal.get("at"), "net": net,
                 "to": ground, "value": value}
    target = {"targetId": f"missing_decoupling:{net}", "category": "missing_decoupling",
              "net": net, "groundNet": ground,
              "capacitanceRangeUF": [DECOUPLING_MIN_UF, DECOUPLING_MAX_UF],
              "expectedValue": value}
    return _accept(operation, target, proposal, net, finding_id, checks,
                   kind="add_decoupling", loads=loads)


def _accept(operation: dict, target: dict, proposal: dict, net: str,
            finding_id: str, checks: list[dict], *, kind: str, loads: list) -> dict:
    load_pins = []
    for x in loads:
        if isinstance(x, dict):
            load_pins.append(f"{x.get('designator')}.{x.get('pinNumber')}")
        else:
            load_pins.append(str(x))
    return {
        "allowed": True,
        "reason": f"{kind} 依据复核通过",
        "operation": operation,
        "semanticTarget": target,
        "binding": {
            "findingId": finding_id,
            "operation": kind,
            "targetId": target["targetId"],
            "net": net,
            "loadPins": load_pins,
        },
        "checks": checks,
    }


def _is_rail(net: str) -> bool:
    upper = str(net or "").upper()
    if upper in GROUND_NETS:
        return False
    return rail_voltage(net) is not None or upper.startswith(("VCC", "VDD", "3V", "5V", "12V"))


def _is_ground(net: str) -> bool:
    return str(net or "").upper() in GROUND_NETS


# ------------------------------------------------------------------ 批量

def gate_plan(proposals: list[dict], ctx: ContextView, *,
              allow_write: bool = True, strict: bool = True) -> dict:
    """对模型给出的整份修复计划做闸门判定。

    任务书 06 整改 P0：**混合非法计划整体拒绝**。
    首轮实测反例：``[合法上拉, {op:set_param}]`` 这种混合计划仍会调用写接口。
    现在 ``strict=True``（默认）下，只要有一条被拒，整份计划就作废：
    ``operations`` 与 ``semanticTargets`` 返回空列表，调用方据此零写入。

    ``strict=False`` 仅用于诊断/离线分析，返回逐条判定供人看，**不得用于写路径**。
    空计划同样返回零操作（空目标不产生通过）。
    """
    accepted: list[dict] = []
    rejected: list[dict] = []
    seen: dict[tuple[str, str], str] = {}

    items = list(proposals or [])
    if not items:
        return {"accepted": [], "rejected": [], "operations": [], "semanticTargets": [],
                "acceptedCount": 0, "rejectedCount": 0, "rejectedWholePlan": True,
                "planVerdict": "empty_plan",
                "note": "空计划不产生任何操作，也不授予任何通过"}

    for i, p in enumerate(items):
        decision = evaluate_proposal(p, ctx, allow_write=allow_write)
        if not decision.get("allowed"):
            rejected.append({"index": i, "proposal": p, "reason": decision.get("reason"),
                             "checks": decision.get("checks", [])})
            continue
        key = (decision["operation"]["op"], decision["binding"]["net"])
        if key in seen:
            rejected.append({"index": i, "proposal": p,
                             "reason": f"重复操作：{key[0]} 已对网络 {key[1]} 放行过一次",
                             "checks": decision.get("checks", [])})
            continue
        seen[key] = decision["binding"]["findingId"]
        accepted.append({"index": i, "proposal": p, **decision})

    whole_rejected = bool(strict and rejected)
    if whole_rejected:
        return {
            "accepted": accepted,           # 保留逐条放行判定，供审计查看
            "rejected": rejected,
            "operations": [],               # 关键：整体拒绝 => 零操作
            "semanticTargets": [],
            "acceptedCount": 0,
            "wouldAcceptCount": len(accepted),
            "rejectedCount": len(rejected),
            "rejectedWholePlan": True,
            "planVerdict": "rejected_mixed_or_invalid",
            "note": "计划中含被拒条目，按 strict 语义整份作废，不执行任何写入",
        }

    return {
        "accepted": accepted,
        "rejected": rejected,
        "operations": [a["operation"] for a in accepted],
        "semanticTargets": [a["semanticTarget"] for a in accepted],
        "acceptedCount": len(accepted),
        "rejectedCount": len(rejected),
        "rejectedWholePlan": False,
        "planVerdict": "accepted" if accepted else "rejected_all",
    }


def classify_unsupported(proposal: dict) -> str:
    """给被拒的写意图一个稳定的分类，便于报告分组。"""
    op = str((proposal or {}).get("op") or "").lower()
    if op in ("set_param", "update_param", "replace_part"):
        return "reject_param_or_part_change"
    if op in ("add_wire", "add_net_label", "add_net_flag", "sch_add_component"):
        return "reject_arbitrary_graph_edit"
    if op in ("pcb_edit", "pcb_move", "pcb_import", "pcb_delete"):
        return "reject_pcb_write"
    if op in ("exec", "run", "shell", "python", "code"):
        return "reject_code_execution"
    return "reject_unsupported_op"
