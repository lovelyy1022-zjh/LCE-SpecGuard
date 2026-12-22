# -*- coding: utf-8 -*-
"""独立语义修复验证器（任务书 04 阶段 A）。

职责：只依据修改前/后编辑器回读上下文与运行时目标契约，逐个判定目标缺陷是否消除。
不调用模型、不读用例真值、不修改工程。生成目标的责任在调用方（审查发现），
验证器只核对证据。

状态语义：
- passed: 修改前证据证实缺陷存在（preconditionVerified）且修改后按判据消除（postconditionVerified）；
- failed: 证据明确表明未消除（仍存在/仅改名/仅改自填属性/靠断线）；
- unknown: 数据缺失或判据证据不足，无法确认；
- unsupported: 该修复路径不自动验证（如未验证的分压比/电平转换），明确保留风险。
未请求修复（targets 为空）整体结果为 None（不适用），不得由空合取产生 True。
"""
from __future__ import annotations

import hashlib
import json
import re

VERIFIER_VERSION = "1.0.2"  # 06 整改：同网/两脚桥接/电源负载校验

# 项目筛查契约（与 tasks 01/02、SOP 及 semantic_assertions 保持一致）
DECOUPLING_MIN_UF = 0.01
DECOUPLING_MAX_UF = 1.0
DEFAULT_PULLUP_OHMS = (1000.0, 10000.0)  # 项目契约的合格上拉阻值区间（可被目标契约覆盖）
LEVEL_SHIFTER_HINTS = ("TXS", "TXB", "SN74LVC", "MAX23", "PCA9306", "电平转换", "LEVEL")


def context_fingerprint(read_data: dict) -> str:
    payload = json.dumps(read_data, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def _rows(read: dict) -> list[dict]:
    nl = (read or {}).get("netlist") or {}
    return nl.get("rows") or []


def _nets(read: dict) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for r in _rows(read):
        if r.get("net"):
            out.setdefault(r["net"], []).append(f"{r.get('designator')}.{r.get('pinNumber')}")
    return {k: sorted(v) for k, v in out.items()}


def _pin_net(read: dict, des: str, num: str):
    for r in _rows(read):
        if r.get("designator") == des and str(r.get("pinNumber")) == str(num):
            return r.get("net") or None
    return "__MISSING__"


def _comp(read: dict, des: str):
    for c in read.get("components") or []:
        if c.get("designator") == des:
            return c
    return None


def _props(comp) -> dict:
    return (comp or {}).get("otherProperty") or {}


def parse_resistance_ohms(value) -> float | None:
    if value is None:
        return None
    s = str(value).strip().lower().replace("Ω", "").replace("ω", "").replace(" ", "")
    m = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)(k|m|g)?", s)
    if not m:
        return None
    mult = {None: 1.0, "k": 1e3, "m": 1e6, "g": 1e9}[m.group(2)]
    return float(m.group(1)) * mult


def parse_capacitance_uf(value) -> float | None:
    if value is None:
        return None
    s = str(value).strip().lower()
    for unit, mult in (("nf", 1e-3), ("uf", 1.0), ("µf", 1.0), ("μf", 1.0), ("pf", 1e-6), ("mf", 1e3)):
        if s.endswith(unit):
            try:
                return float(s[: -len(unit)]) * mult
            except ValueError:
                return None
    return None


def parse_voltage_v(value) -> float | None:
    if value is None:
        return None
    m = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*v", str(value), re.I)
    return float(m.group(1)) if m else None


def _mentioned_values(text: str, kind: str) -> list[float]:
    """从描述/料号名称中提取带单位的阻值或容值，用于与 Value 字段交叉核对。"""
    out: list[float] = []
    if kind == "resistor":
        for m in re.finditer(r"([0-9]+(?:\.[0-9]+)?)\s*([kKmM]?)\s*(?:Ω|ω|ohm|OHM)", text or ""):
            mult = {"": 1.0, "k": 1e3, "K": 1e3, "m": 1e6, "M": 1e6}[m.group(2)]
            out.append(float(m.group(1)) * mult)
    else:
        for m in re.finditer(r"([0-9]+(?:\.[0-9]+)?)\s*(nF|uF|µF|μF|pF|mF)", text or "", re.I):
            unit = m.group(2).lower().replace("µ", "u").replace("μ", "u")
            mult = {"nf": 1e-3, "uf": 1.0, "pf": 1e-6, "mf": 1e3}[unit]
            out.append(float(m.group(1)) * mult)
    return out


def identity_conflicts(comp, kind: str, target: dict | None = None) -> list[str]:
    """核对实际回读的型号/描述/Value 是否自洽，并与目标契约的期望值比较。

    只依据回读字段；不信任调用方自填的 Value 单独成立。典型反例：
    Value=4.7k 但实际料号为 0603WAF5101T5E、Description/LCSC 名称均为 5.1k。
    """
    if comp is None:
        return ["修改后找不到桥接器件"]
    props = _props(comp)
    actual = parse_resistance_ohms(props.get("Value")) if kind == "resistor" else parse_capacitance_uf(props.get("Value"))
    if actual is None:
        return [f"回读 Value 无法解析: {props.get('Value')!r}"]
    conflicts: list[str] = []
    expected_keyword = (target or {}).get("expectedPartKeyword")
    actual_keyword = str(comp.get("componentName") or comp.get("symbolName") or "")
    if expected_keyword and actual_keyword != expected_keyword:
        conflicts.append(f"实际料号 {actual_keyword or '(空)'} != 期望 {expected_keyword}")
    expected_value = (target or {}).get("expectedValue")
    if expected_value is not None:
        ev = parse_resistance_ohms(expected_value) if kind == "resistor" else parse_capacitance_uf(expected_value)
        if ev is None or abs(actual - ev) > max(1e-12, abs(ev) * 1e-6):
            conflicts.append(f"回读 Value {props.get('Value')!r} != 期望 {expected_value!r}")
    for field in ("Description", "LCSC Part Name", "Datasheet"):
        for v in _mentioned_values(str(props.get(field) or ""), kind):
            if abs(v - actual) > max(1e-12, abs(actual) * 1e-6):
                conflicts.append(f"{field} 出现 {v:g} 与 Value {actual:g} 不一致")
                break
    return conflicts


def _is_resistor(comp) -> bool:
    """判电阻。06 整改：不能只看 footprint 前缀。

    实测问题：测试夹具里 MCU 的 footprint 被写成 ``R0603``，旧逻辑直接
    ``fp.startswith("R")`` 就把它判成电阻，导致「电源网无 IC 负载」，
    进而把正确的去耦修复判失败。现在要求**封装前缀与器件名/位号特征互相印证**：
    位号以 R 开头，或料号含 WAF，或（封装像电阻且 Value 可解析为阻值且名字不含 IC 特征）。
    """
    if comp is None:
        return False
    fp = (comp.get("footprint") or "").upper()
    name = (comp.get("componentName") or comp.get("name") or "").upper()
    des = str(comp.get("designator") or "").upper()
    if des.startswith("R"):
        return True
    if "WAF" in name:
        return True
    # 名字像 IC 的（MCU/STM/芯片型号）一律不当电阻，即使封装写错
    ic_hints = ("STM", "MCU", "IC", "SENSOR", "LMV", "NE555", "TLC", "TP4056",
                "DW01", "8205", "BME", "74HC", "AMS", "LDO")
    if any(h in name for h in ic_hints):
        return False
    return (fp.startswith("R") and parse_resistance_ohms(_props(comp).get("Value")) is not None
            and "C0" not in fp)


def _is_capacitor(comp) -> bool:
    if comp is None:
        return False
    fp = (comp.get("footprint") or "").upper()
    return fp.startswith("C") or parse_capacitance_uf(_props(comp).get("Value")) is not None


def _find_bridge(read, from_net, to_net, kind, value_ok):
    """找**一端在 from_net、另一端在 to_net** 且值合格、类型正确的两脚器件。

    任务书 06 整改 P0（同网误判）：旧实现只判断
    ``from_net in nets and to_net in nets``，当 from_net == to_net（例如把
    ``missing_decoupling:GND`` 的两端都写成 GND）时，任何两脚都落在 GND 的电容
    （实测 C903：pin1=GND、pin2=GND）都会被判成"桥接通路"，从而把**根本没接
    到目标网**的器件算作修复成功。现在要求：
        1. 两端网络必须不同（同网不是桥接）；
        2. 必须存在**两个不同引脚**分别落在两端网络，不能一个引脚算两端；
        3. 器件必须恰好是两脚件（三脚以上不是无源桥接件）。
    """
    if not from_net or not to_net or from_net == to_net:
        return None
    for c in read.get("components") or []:
        des = c.get("designator")
        if kind == "resistor" and not _is_resistor(c):
            continue
        if kind == "capacitor" and not _is_capacitor(c):
            continue
        pins = c.get("pins") or []
        if len(pins) != 2:
            # 两脚桥接件必须恰好两脚；三脚及以上不是无源桥接
            continue
        p1, p2 = pins[0], pins[1]
        n1 = _pin_net(read, des, str(p1.get("pinNumber")))
        n2 = _pin_net(read, des, str(p2.get("pinNumber")))
        if {n1, n2} == {from_net, to_net} and n1 != n2 and value_ok(c):
            return {"designator": des, "value": _props(c).get("Value"),
                    "componentName": c.get("componentName") or c.get("symbolName"),
                    "nets": sorted(str(n) for n in (n1, n2))}
    return None


def _is_power_rail_name(net: str) -> bool:
    """按命名判断电源轨（去耦只对电源网成立）。"""
    upper = str(net or "").upper()
    if not upper or upper in ("GND", "AGND", "DGND", "VSS", "0V", "EARTH"):
        return False
    return upper.startswith(("VCC", "VDD", "3V", "5V", "12V", "VBUS", "VBAT", "VIN", "AVDD", "DVDD"))


def _is_ground_name(net: str) -> bool:
    return str(net or "").upper() in ("GND", "AGND", "DGND", "VSS", "0V", "EARTH")


def _ic_power_loads_on(read, net):
    """列出该网络上的 IC 电源/地脚负载（用于去耦与负载保护校验）。

    判定按**器件类型**而非引脚数：排除电阻、电容与连接器/端子，
    其余器件的引脚即为 IC 负载。不用"引脚数 >=3"是因为：
      1) 简化夹具/子电路符号可能只有 2 个引脚；
      2) 引脚数不是"是不是 IC"的可靠判据，类型才是。
    """
    out = []
    for r in _rows(read):
        if r.get("net") != net:
            continue
        des = str(r.get("designator") or "")
        comp = _comp(read, des)
        if comp is None:
            continue
        if _is_resistor(comp) or _is_capacitor(comp):
            continue
        blob = " ".join(str(comp.get(k) or "") for k in
                        ("componentName", "symbolName", "footprint")).upper()
        if des.upper().startswith(("J", "CN", "TP", "BT", "F")) or any(
                h in blob for h in ("TYPE-C", "USB", "HEADER", "CONN",
                                    "TERMINAL", "XH2.54", "SOCKET", "PLUG")):
            continue
        out.append((des, str(r.get("pinNumber")), r.get("net")))
    return out


def _protected_load_pins(before, nets, exclude_kind):
    """修改前目标网络上的负载引脚（排除桥接器件自身）：修复后必须仍存在且同网。"""
    out = []
    for r in _rows(before):
        if r.get("net") not in nets:
            continue
        comp = _comp(before, r.get("designator"))
        if exclude_kind == "resistor" and _is_resistor(comp):
            continue
        if exclude_kind == "capacitor" and _is_capacitor(comp):
            continue
        out.append((r.get("designator"), str(r.get("pinNumber")), r.get("net")))
    return out


def _protection_violations(protected, after):
    bad = []
    for des, num, net in protected:
        cur = _pin_net(after, des, num)
        if cur != net:
            bad.append({"designator": des, "pinNumber": num, "expectedNet": net, "actualNet": None if cur == "__MISSING__" else cur})
    return bad


def _load_evidence_table(target, trusted=None):
    """制造商证据表（04B 信任边界）：生产路径只信包内预核实表，目标携带的
    evidenceTable 一律忽略（调用方可填 ≠ 受控来源）。测试注入走 trusted_evidence_table
    参数（verify_target 的关键字参数），绝不走目标字段。目标可带 evidenceId 引用
    表内条目 id。条目须含 manufacturerPart + ratedVoltageV + sourceSha256(64hex)。"""
    entries = None
    if trusted is not None:
        entries = trusted
    else:
        try:
            import json as _json
            from pathlib import Path as _P
            doc = _json.loads((_P(__file__).resolve().parent / "manufacturer_evidence.json").read_text(encoding="utf-8"))
            entries = doc.get("entries") or []
        except Exception:
            entries = []
    want_id = (target or {}).get("evidenceId")
    if want_id:
        entries = [e for e in (entries or []) if isinstance(e, dict) and str(e.get("evidenceId") or "") == str(want_id)]
    valid = []
    for e in entries or []:
        if not isinstance(e, dict):
            continue
        if not e.get("manufacturerPart") or e.get("ratedVoltageV") is None:
            continue
        if not re.fullmatch(r"[0-9a-fA-F]{64}", str(e.get("sourceSha256") or "")):
            continue
        valid.append(e)
    return valid


def _evidence_entry_rating(comp, table):
    """按完整型号(+供应商号若条目声明)匹配证据表；返回 (ratedV, entry, supplierMismatch)。"""
    if comp is None:
        return None, None, False
    mp = str((_props(comp).get("Manufacturer Part") or comp.get("manufacturerPart") or "")).strip()
    supplier = str(comp.get("lcsc") or _props(comp).get("Supplier Part") or "").strip()
    mismatch = False
    for e in table:
        if str(e.get("manufacturerPart")) != mp:
            continue
        if e.get("supplierPart") and supplier and str(e["supplierPart"]) != supplier:
            mismatch = True
            continue
        return float(e["ratedVoltageV"]), e, False
    return None, None, mismatch


def _member(read, des, num) -> bool:
    return _pin_net(read, des, str(num)) not in (None, "__MISSING__")


def _rating_from_manufacturer(comp) -> float | None:
    """从制造商字段（Description/otherProperty 中的额定电压描述）解析耐压。"""
    if comp is None:
        return None
    props = _props(comp)
    for key in ("Description", "LCSC Part Name"):
        v = props.get(key)
        if v:
            r = parse_voltage_v(v)
            if r is not None and re.search(r"额定|rated|voltage", str(v), re.I):
                return r
    return None


def verify_target(target: dict, before: dict, after: dict, identity: dict, trusted_evidence_table=None) -> dict:
    cat = target.get("category")
    tid = target.get("targetId") or f"{cat}:{target.get('net') or target.get('designator')}"
    ev: list[dict] = []
    assumptions: list[str] = []
    unresolved: list[str] = []
    fp_before = context_fingerprint(before) if before else None
    fp_after = context_fingerprint(after) if after else None
    base = {"targetId": tid, "category": cat, "status": "unknown",
            "preconditionVerified": False, "postconditionVerified": False,
            "evidence": ev, "assumptions": assumptions, "unresolved": unresolved,
            "verifierVersion": VERIFIER_VERSION,
            "contextFingerprints": {"before": fp_before, "after": fp_after},
            "identity": identity}
    if not before or not after:
        unresolved.append("缺少修改前或修改后完整回读上下文")
        return base
    try:
        _rows(before); _rows(after)
    except Exception as exc:  # noqa: BLE001
        unresolved.append(f"回读网表不可用: {exc}")
        return base
    if cat in ("missing_pullup", "missing_decoupling"):
        if cat == "missing_pullup":
            net, other = target.get("net"), target.get("supplyNet") or target.get("pullToNet")
            kind = "resistor"
            lo, hi = DEFAULT_PULLUP_OHMS
            rng = target.get("resistanceOhms") or {}
            lo = float(rng.get("min", lo)); hi = float(rng.get("max", hi))
            def ok_val(c):
                v = parse_resistance_ohms(_props(c).get("Value"))
                return v is not None and lo <= v <= hi
            extra_ev = {"resistanceRange": [lo, hi]}
        else:
            net, other = target.get("net"), target.get("groundNet", "GND")
            kind = "capacitor"
            def ok_val(c):
                v = parse_capacitance_uf(_props(c).get("Value"))
                return v is not None and DECOUPLING_MIN_UF <= v <= DECOUPLING_MAX_UF
            extra_ev = {"capacitanceRangeUF": [DECOUPLING_MIN_UF, DECOUPLING_MAX_UF]}
            assumptions.append("仅验证网络级筛查存在性（10nF~1uF 跨目标网-GND），不宣称 PCB 就近布局合格")
        if not net or not other:
            unresolved.append("目标契约缺少网络身份（net/对端网络）")
            return base
        # ---- 任务书 06 整改 P0：同网误判与目标合法性前置校验 ----
        # 实测反例（事务 42e5ce32）：目标 missing_decoupling:GND 把 net 与 groundNet
        # 都写成 GND，C903 两脚全在 GND，旧逻辑仍判 passed。此处先拒绝这类目标。
        if str(net) == str(other):
            unresolved.append(
                f"目标契约两端网络相同（net={net!r}，对端={other!r}）："
                f"同网不构成桥接通路，不能判定修复")
            ev.append({"check": "distinct_nets", "net": net, "otherNet": other,
                       "ok": False})
            base["status"] = "failed"
            return base
        ev.append({"check": "distinct_nets", "net": net, "otherNet": other, "ok": True})
        if cat == "missing_decoupling":
            # 去耦只对电源网成立：目标是地网或信号网时直接拒绝
            if _is_ground_name(net) or not _is_power_rail_name(net):
                unresolved.append(
                    f"目标网 {net!r} 不是电源轨，去耦判据不适用（不能对地/信号网判去耦）")
                ev.append({"check": "target_is_power_rail", "net": net, "ok": False})
                base["status"] = "failed"
                return base
            ev.append({"check": "target_is_power_rail", "net": net, "ok": True})
            if not _is_ground_name(other):
                unresolved.append(f"去耦对端 {other!r} 不是地网")
                ev.append({"check": "other_is_ground", "otherNet": other, "ok": False})
                base["status"] = "failed"
                return base
            # 电源负载校验：目标网必须有 IC 电源脚，否则不是"缺去耦"
            loads = _ic_power_loads_on(before, net)
            if not loads:
                unresolved.append(
                    f"目标网 {net!r} 修改前没有 IC 电源负载引脚，不能认定为缺去耦对象")
                ev.append({"check": "ic_power_loads", "net": net, "loads": [], "ok": False})
                base["status"] = "failed"
                return base
            ev.append({"check": "ic_power_loads", "net": net, "ok": True,
                       "count": len(loads),
                       "loads": [f"{d}.{p}" for d, p, _n in loads]})
        else:
            # 上拉目标必须是信号网、对端必须是电源轨（不能对电源/地判缺上拉）
            if _is_ground_name(net) or _is_power_rail_name(net):
                unresolved.append(f"目标网 {net!r} 是电源/地轨，不是开漏信号网，上拉判据不适用")
                ev.append({"check": "target_is_signal_net", "net": net, "ok": False})
                base["status"] = "failed"
                return base
            if not _is_power_rail_name(other):
                unresolved.append(f"上拉对端 {other!r} 不是电源轨")
                ev.append({"check": "supply_is_rail", "supplyNet": other, "ok": False})
                base["status"] = "failed"
                return base
            ev.append({"check": "target_is_signal_net", "net": net, "ok": True})
            ev.append({"check": "supply_is_rail", "supplyNet": other, "ok": True})
        # 负载保护契约：修改前目标网（及对端网）的非桥接引脚必须在修改后仍存在且同网
        protected = _protected_load_pins(before, {net, other}, kind)
        if not protected:
            unresolved.append("修改前目标网络无负载引脚证据（缺目标身份），不能以空网络判定缺陷存在与修复")
            ev.append({"check": "protected_loads", "pins": [], "note": "empty"})
            return base
        pre = _find_bridge(before, net, other, kind, ok_val)
        post = _find_bridge(after, net, other, kind, ok_val)
        violations = _protection_violations(protected, after)
        conflicts = identity_conflicts(_comp(after, post["designator"]), kind, target) if post else []
        if post is not None:
            post["identityConflicts"] = conflicts
        base["preconditionVerified"] = pre is None
        base["postconditionVerified"] = post is not None and not violations and not conflicts
        ev.append({"check": "bridge_before", "net": net, "otherNet": other, "qualifyingBefore": pre})
        ev.append({"check": "bridge_after", "net": net, "otherNet": other, "found": post, **extra_ev})
        ev.append({"check": "protected_loads", "count": len(protected), "violations": violations})
        if pre is not None:
            unresolved.append("修改前目标网已存在合格通路，非可修复缺陷")
            base["status"] = "failed"
        elif post is not None and conflicts:
            unresolved.append("实际回读型号/Value/描述冲突，不能认定按目标规格修复：" + "；".join(conflicts))
            base["status"] = "failed"
        elif post is not None and violations:
            unresolved.append(f"修复以删除/断开 {len(violations)} 个受保护负载引脚为代价，不能认定消除（删负载假修复）")
            base["status"] = "failed"
        elif post is not None:
            base["status"] = "passed"
        else:
            unresolved.append("修改后仍未找到合格通路（类型/参数/另一端网络均须符合）")
            base["status"] = "failed"
        return base
    if cat == "insufficient_voltage_derating":
        des = target.get("designator")
        threshold = float(target.get("thresholdV") or 0)
        cb, ca = _comp(before, des), _comp(after, des)
        rb = parse_voltage_v(_props(cb).get("Voltage Rating")) if cb else None
        ra = parse_voltage_v(_props(ca).get("Voltage Rating")) if ca else None
        mp_b = str((_props(cb).get("Manufacturer Part") or (cb or {}).get("manufacturerPart") or "")).strip()
        mp_a = str((_props(ca).get("Manufacturer Part") or (ca or {}).get("manufacturerPart") or "")).strip()
        table = _load_evidence_table(target, trusted_evidence_table)
        mr_a, entry_a, supplier_mismatch = _evidence_entry_rating(ca, table)
        base["preconditionVerified"] = bool(rb is not None and threshold and rb < threshold)
        ev.append({"check": "rating", "designator": des, "thresholdV": threshold,
                   "before": {"voltageRating": rb, "manufacturerPart": mp_b},
                   "after": {"voltageRating": ra, "manufacturerPart": mp_a},
                   "evidenceTableHits": 1 if entry_a else 0,
                   "manufacturerRatingV": mr_a, "supplierMismatch": supplier_mismatch,
                   "note": "工程内可编辑字段(Voltage Rating/Description/型号字符串)不作为制造商证据"})
        if cb is None or ca is None:
            unresolved.append(f"器件 {des} 在前后上下文中缺失")
            return base
        if not base["preconditionVerified"]:
            unresolved.append("修改前耐压证据不支持不足（缺额定值或未低于阈值）")
            base["status"] = "failed" if rb is not None else "unknown"
            return base
        if ra is None or ra < threshold:
            unresolved.append("修改后额定值仍低于阈值")
            base["status"] = "failed"
            return base
        if mp_a and mp_a == mp_b:
            unresolved.append("制造商型号未变：仅改电压属性/描述不能证明器件耐压提升")
            base["status"] = "failed"
            return base
        def _lib_sig(c):
            return tuple(str((c or {}).get(k) or "") for k in ("componentName", "lcsc", "supplierId", "libraryUuid"))
        if _lib_sig(ca) == _lib_sig(cb) and any(_lib_sig(ca)):
            unresolved.append("器件库身份未变（未实际换料）：仅修改工程字段不能证明耐压提升")
            base["status"] = "failed"
            return base
        if supplier_mismatch:
            unresolved.append("实际器件供应商号与证据条目不一致（来源属于另一型号）")
            base["status"] = "failed"
            return base
        if entry_a is None:
            unresolved.append("无匹配的预核实制造商证据（型号+来源哈希），不能认定耐压已提升")
            base["status"] = "unknown"
            return base
        if mr_a < threshold:
            unresolved.append(f"证据表额定值 {mr_a}V 仍低于阈值 {threshold}V")
            base["status"] = "failed"
            return base
        if ra != mr_a:
            unresolved.append(f"工程内 Voltage Rating={ra}V 与证据表额定 {mr_a}V 矛盾")
            base["status"] = "failed"
            return base
        base["postconditionVerified"] = True
        base["status"] = "passed"
        ev.append({"check": "manufacturer_evidence", "entry": entry_a})
        return base
    if cat == "over_voltage_direct_drive":
        net = target.get("net")
        src = target.get("source") or {}
        tgt = target.get("target") or {}
        def direct(read):
            if src.get("designator") and tgt.get("designator"):
                ns = _pin_net(read, src["designator"], str(src.get("pinNumber")))
                nt = _pin_net(read, tgt["designator"], str(tgt.get("pinNumber")))
                return ns != "__MISSING__" and ns is not None and ns == nt, ns, nt
            members = set(_nets(read).get(net or "", []))
            return bool(members), members, members
        pre_direct, ns_b, nt_b = direct(before)
        post_direct, ns_a, nt_a = direct(after)
        ev.append({"check": "direct_connection", "net": net,
                   "before": {"sourceNet": str(ns_b), "targetNet": str(nt_b)},
                   "after": {"sourceNet": str(ns_a), "targetNet": str(nt_a)}})
        # 04B：调用方提供的 bounds/divider/outputMax 等声明一律不可信（忽略，仅记录存在）
        ignored_claims = [k for k in ("boundsEvidence", "dividerEvidence", "sourceVoltageMax", "targetInputMaxV") if k in target]
        if ignored_claims:
            ev.append({"check": "ignored_untrusted_claims", "fields": ignored_claims,
                       "note": "跨压自动修复本轮关闭：声明字段不参与判定，只依据实际回读拓扑"})
        base["preconditionVerified"] = bool(pre_direct)
        def divider_like(read):
            for c in read.get("components") or []:
                if not _is_resistor(c):
                    continue
                nets = {_pin_net(read, c.get("designator"), str(p.get("pinNumber"))) for p in c.get("pins") or []}
                vals = [n for n in nets if n not in (None, "__MISSING__")]
                if len(vals) >= 2:
                    return {"designator": c.get("designator"), "nets": sorted(vals)}
            return None
        def converter_like(read):
            for c in read.get("components") or []:
                blob = " ".join(str(c.get(k) or "") for k in ("componentName", "name", "designator")).upper()
                blob += " " + " ".join(str(v) for v in _props(c).values()).upper()
                if any(h in blob for h in LEVEL_SHIFTER_HINTS):
                    return c.get("designator")
            return None
        div = divider_like(after)
        conv = converter_like(after)
        if div:
            ev.append({"check": "divider_candidate", **div})
        if conv:
            ev.append({"check": "converter_candidate", "designator": conv})
        if not pre_direct:
            unresolved.append("修改前未证实源/目标直连（证据不足）")
            return base
        if post_direct:
            unresolved.append("修改后仍直连（跨压直连风险未消除）")
            base["status"] = "failed"
            return base
        # 直连已解除但无独立核验的分压/转换验证能力（04B 关闭该通过路径）：统一 unsupported
        if div or conv:
            unresolved.append("检测到分压/转换候选，但本轮不验证比例/型号，不自动判修复成功")
            base["status"] = "unsupported"
            return base
        unresolved.append("仅断开连接不能认定修复（相关连接契约被破坏）")
        base["status"] = "failed"
        return base
    base["status"] = "unsupported"
    unresolved.append(f"不支持自动验证的类别: {cat}")
    return base


def verify_semantic_targets(targets: list[dict] | None, before: dict, after: dict,
                            identity: dict, trusted_evidence_table=None) -> dict:
    """整体语义验证结果。无目标时 passed=None（未请求），禁止空合取 True。"""
    if not targets:
        return {"requested": False, "verifierVersion": VERIFIER_VERSION,
                "passed": None, "targets": [],
                "note": "未请求语义修复验证（空目标不产生通过）"}
    results = [verify_target(t, before, after, identity or {}, trusted_evidence_table=trusted_evidence_table) for t in targets]
    statuses = [r["status"] for r in results]
    if any(s == "failed" for s in statuses):
        passed = False
    elif all(s == "passed" for s in statuses):
        passed = True
    else:
        passed = None  # unknown/unsupported：未验证，不得授修复成功
    return {"requested": True, "verifierVersion": VERIFIER_VERSION,
            "passed": passed, "targets": results}
