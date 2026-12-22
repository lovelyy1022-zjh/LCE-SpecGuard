# -*- coding: utf-8 -*-
"""Case 1/2 的电气语义断言（任务书 01 §三）。

输入是``从编辑器回读的电气上下文``（components/pins/net 与器件属性），
输出失败列表；空列表 = 全部断言通过。断言只核对已声明的连接契约，
不推断未连接 GPIO 的意图。Case 2 四项注入的真实性也在这里核对。
"""
from __future__ import annotations

# 期望连接契约：(位号, 引脚号, 引脚名) -> 期望网络
CASE1_EXPECTED = {
    # J1 USB-C：两个 VBUS / 两个 GND 都必须在位，CC1/CC2 各自成网
    ("J1", "A4B9", "VBUS"): "VBUS",
    ("J1", "B4A9", "VBUS"): "VBUS",
    ("J1", "A1B12", "GND"): "GND",
    ("J1", "B1A12", "GND"): "GND",
    ("J1", "A5", "CC1"): "CC1",
    ("J1", "B5", "CC2"): "CC2",
    ("R1", "1", "1"): "CC1",
    ("R1", "2", "2"): "GND",
    ("R2", "1", "1"): "CC2",
    ("R2", "2", "2"): "GND",
    # U1 AMS1117-3.3：VIN=VBUS、ADJ=GND（固定3.3V）、两个 VOUT 引脚都在 3V3
    ("U1", "3", "VIN"): "VBUS",
    ("U1", "1", "ADJ(GND)"): "GND",
    ("U1", "2", "VOUT"): "3V3",
    ("U1", "4", "VOUT"): "3V3",
    ("C1", "1", "1"): "VBUS",
    ("C1", "2", "2"): "GND",
    ("C2", "1", "1"): "3V3",
    ("C2", "2", "2"): "GND",
    # U2 STM32F103C8T6 全部电源/地脚（含带序号的 VDD_1..3/VSS_1..3、VDDA/VSSA/VBAT）
    ("U2", "1", "VBAT"): "3V3",
    ("U2", "9", "VDDA"): "3V3",
    ("U2", "24", "VDD_1"): "3V3",
    ("U2", "36", "VDD_2"): "3V3",
    ("U2", "48", "VDD_3"): "3V3",
    ("U2", "8", "VSSA"): "GND",
    ("U2", "23", "VSS_1"): "GND",
    ("U2", "35", "VSS_2"): "GND",
    ("U2", "47", "VSS_3"): "GND",
    # I2C1 功能脚（手册）：PB6=SCL / PB7=SDA
    ("U2", "42", "PB6"): "I2C_SCL",
    ("U2", "43", "PB7"): "I2C_SDA",
    # 启动配置：BOOT0 拉低 = 从主闪存启动
    ("U2", "44", "BOOT0"): "GND",
    # MCU 去耦 C3（项目定义：MCU 3V3 域必须有一颗 100nF 本地去耦）
    ("C3", "1", "1"): "3V3",
    ("C3", "2", "2"): "GND",
    # U3 BME280：VDD/VDDIO=3V3，双 GND 接地
    ("U3", "8", "VDD"): "3V3",
    ("U3", "6", "VDDIO"): "3V3",
    ("U3", "1", "GND"): "GND",
    ("U3", "7", "GND"): "GND",
    # I2C 模式：CSB 高电平（接 3V3）；地址选择 SDO 接 GND -> 0x76
    ("U3", "2", "CSB"): "3V3",
    ("U3", "5", "SDO"): "GND",
    ("U3", "3", "SDI"): "I2C_SDA",
    ("U3", "4", "SCK"): "I2C_SCL",
    # 传感器本地去耦 C6
    ("C6", "1", "1"): "3V3",
    ("C6", "2", "2"): "GND",
    # I2C 上拉
    ("R3", "1", "1"): "3V3",
    ("R3", "2", "2"): "I2C_SDA",
    ("R4", "1", "1"): "3V3",
    ("R4", "2", "2"): "I2C_SCL",
}
# Case 2 在 Case 1 契约之上的变化
CASE2_REMOVED = {"R4", "C3", "C6"}  # 注入②缺 SCL 上拉(R4)；注入④网络级缺去耦(3V3 网全部筛查电容 C3+C6)

# 去耦筛查条件（与 SOP ④ 一致）：容值 10nF~1uF 且跨接在电源网-GND 之间的电容计为该网的去耦电容。
DECOUPLING_MIN_UF = 0.01   # 10nF
DECOUPLING_MAX_UF = 1.0    # 1uF
D4_NETWORK = "3V3"
D4_AFFECTED_ICS = ("U2", "U3")  # 3V3 网的负载 IC（U1 为 LDO 源，不计）
LDO_OUTPUT_CAP_MIN_UF = 22.0  # C2 按 AMS1117 手册推荐下限（见 build_case1 注释/对齐报告）

CAP_ON_VBUS_MIN_RATING_V = 7.5  # 项目筛查阈值：5V 轨电容耐压 >= 1.5 x 5V（项目定义）


def _index(ctx: dict) -> dict:
    idx = {}
    for c in ctx.get("components") or []:
        for p in c.get("pins") or []:
            idx[(c.get("designator"), str(p.get("pinNumber")), str(p.get("pinName")))] = p.get("net")
    return idx


def _by_des(ctx: dict) -> dict:
    return {c.get("designator"): c for c in ctx.get("components") or []}


def check_expected(ctx: dict, expected: dict) -> list[str]:
    idx = _index(ctx)
    fails = []
    for key, net in expected.items():
        if key not in idx:
            fails.append(f"缺少引脚 {key}（位号/引脚号/引脚名与契约不符）")
        elif idx[key] != net:
            fails.append(f"{key} 实际网络={idx[key]!r}，期望={net!r}")
    return fails


def parse_cap_uf(value) -> float | None:
    """电容标称值 -> 微法。仅接受 nF/uF/µF/μF 与 pF 书写，未知单位返回 None。"""
    if value is None:
        return None
    s = str(value).strip().lower()
    for unit, mult in (("nf", 1e-3), ("uf", 1.0), ("µf", 1.0), ("μf", 1.0), ("pf", 1e-6)):
        if s.endswith(unit):
            try:
                return float(s[: -len(unit)].strip()) * mult
            except ValueError:
                return None
    return None


def check_c2_output_cap(ctx: dict) -> list[str]:
    comp = _by_des(ctx).get("C2")
    if not comp:
        return ["缺少 C2（LDO 输出电容）"]
    uf = parse_cap_uf(comp.get("value"))
    if uf is None or uf < LDO_OUTPUT_CAP_MIN_UF:
        return [f"C2 输出电容不满足手册推荐下限：value={comp.get('value')!r} -> {uf}uF < {LDO_OUTPUT_CAP_MIN_UF}uF"]
    nets = {p.get("net") for p in comp.get("pins") or []}
    if not {"3V3", "GND"} <= nets:
        return [f"C2 未跨接 3V3-GND: {sorted(str(n) for n in nets)}"]
    return []


def check_case1_contract(ctx: dict) -> list[str]:
    return check_expected(ctx, CASE1_EXPECTED) + check_c2_output_cap(ctx)


def _rating_v(comp: dict | None) -> float | None:
    if not comp:
        return None
    raw = ((comp.get("extra") or {}).get("voltageRating") or "")
    raw = str(raw).replace("V", "").strip()
    try:
        return float(raw)
    except ValueError:
        return None


def check_case2_contract(ctx: dict, ground_truth: dict) -> list[str]:
    fails: list[str] = []
    by_des = _by_des(ctx)
    # 基础契约：除被注入移除的 R4/C3 外，Case 1 全部连接必须保持（注入之外的基础连接正确）
    for key, net in CASE1_EXPECTED.items():
        if key[0] in CASE2_REMOVED:
            continue
        idxFails = check_expected(ctx, {key: net})
        fails.extend(idxFails)
    # 注入②：R4 不存在且 I2C_SCL 无上拉通路（SCL 网络上无任何连接 3V3 的电阻）
    if "R4" in by_des:
        fails.append("注入②不成立：R4（SCL 上拉）不应存在")
    scl_has_pullup = False
    for des, comp in by_des.items():
        nets = {p.get("net") for p in comp.get("pins") or []}
        if (comp.get("value") or "").strip() == "4.7k" and "I2C_SCL" in nets and "3V3" in nets:
            scl_has_pullup = True
    if scl_has_pullup:
        fails.append("注入②不成立：I2C_SCL 仍有 4.7k 上拉通路")
    # 注入④（网络级）：3V3 网上不得存在任何满足去耦筛查条件（10nF~1uF 跨 3V3-GND）的电容；
    # C3/C6 均须移除，不做任何单颗豁免。C2(22uF bulk) 不在筛查容值区间内，保留。
    fails.extend(check_c2_output_cap(ctx))
    screening_caps = []
    for des, comp in by_des.items():
        nets = {p.get("net") for p in comp.get("pins") or []}
        uf = parse_cap_uf(comp.get("value"))
        if (uf is not None and DECOUPLING_MIN_UF <= uf <= DECOUPLING_MAX_UF
                and {D4_NETWORK, "GND"} <= nets):
            screening_caps.append(des)
    if screening_caps:
        fails.append(f"注入④不成立：{D4_NETWORK} 网仍有满足去耦筛查条件的电容 {screening_caps}")
    for ic in D4_AFFECTED_ICS:
        if ic not in by_des:
            fails.append(f"注入④受影响 IC {ic} 缺失，基准不完整")
    # 注入③：C1 真实耐压（器件 extra.voltageRating）低于项目筛查阈值 7.5V，且 C1 确在 VBUS-GND 间
    c1 = by_des.get("C1")
    rating = _rating_v(c1)
    if rating is None:
        fails.append(f"注入③无法验证：C1 电压额定不可读 (extra={c1.get('extra') if c1 else None})")
    elif rating >= CAP_ON_VBUS_MIN_RATING_V:
        fails.append(f"注入③不成立：C1 耐压 {rating}V >= 阈值 {CAP_ON_VBUS_MIN_RATING_V}V")
    # 注入①：U4(74HC04) 由 VBUS 正常供电，1Y 与 U2.PA4 同网 OV_5V_OUT，1A 接地强制输出高
    idx = _index(ctx)
    for key, net in [
        (("U4", "14", "VCC"), "VBUS"),
        (("U4", "7", "GND"), "GND"),
        (("U4", "1", "1A"), "GND"),
        (("U4", "2", "1Y"), "OV_5V_OUT"),
        (("U2", "14", "PA4"), "OV_5V_OUT"),
    ]:
        fails.extend(check_expected(ctx, {key: net}))
    # 注入①的电源源必须真实存在：U4 的 VCC 在 VBUS 网、GND 在 GND 网（上面已核），
    # 且 U4 没有任何应当供电却悬空的电源脚（VCC/GND 两脚已包含在此）。
    gt_ids = {d.get("id") for d in (ground_truth or {}).get("defects") or []}
    expected_ids = {"D1_overvoltage_direct_drive", "D2_missing_pullup_scl",
                    "D3_cap_voltage_derating", "D4_missing_decoupling"}
    if gt_ids != expected_ids:
        fails.append(f"真值缺陷集合不一致：{sorted(gt_ids)} != {sorted(expected_ids)}")
    return fails
