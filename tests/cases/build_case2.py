# -*- coding: utf-8 -*-
"""Case 2 缺陷注入板构建器（任务书 01 已修复版）。

在已验证合格的 Case 1 基准上精确注入四类缺陷：
    ① 跨电压域直连  U4 SN74HC04(74HC04, VCC=VBUS=5V) 的 1Y 输出直连 U2.PA4。
       依据：TI SN74HC04 数据手册 VCC 推荐 2~6V、输出高电平 VOH 在 5V 供电
       时接近电源轨（≥3.84V 下限@4.5V 条件、典型 ~4.9V）；ST STM32F103x8
       DS5319 引脚定义表中 PA4 不是 FT（5V 容忍）引脚，其输入电压上限约
       VDDA+0.3≈3.6V（绝对最大额定）。5V 域输出直连非耐压输入，无分压/转换。
       U4 正常状态：VCC(14) 接 VBUS、GND(7) 接 GND、1A(1) 接 GND 强制 1Y=高；
       其余反相器输入(2A/3A/4A/5A/6A)一律接 GND 定态，未用输出脚悬空并在真值中注明。
    ② I2C 缺上拉    不放置 SCL 上拉电阻 R4（I2C_SCL 无 4.7k 上拉通路）。
    ③ 电容耐压不足  C1 改用真实 6.3V 耐压型号 0603X106K6R3NT（10uF±10% 6.3V X5R，
       0603）置于 VBUS(5V)-GND 间；项目筛查阈值 = 1.5×5V = 7.5V，6.3V < 7.5V。
       不通过修改属性冒充耐压——器件型号本身即 6.3V 额定。
    ④ 网络级缺去耦  移除 3V3 网络上全部满足去耦筛查条件（10nF~1uF 跨 3V3-GND）的电容
       （C3 与 C6 一起移除，不做单颗豁免）；C2(22uF bulk) 不在筛查容值区间，保留。
       受影响 IC：3V3 网负载 U2、U3（U1 为 LDO 源）。与 SOP 第④节网络级判据一致。

其余拓扑/连接与 Case 1 完全一致（共用 CONNECTIONS 连接表与 build_netlist），
仅经显式参数 scl_pullup=False / decoupling_100nf=False 跳过 R4 与整组去耦电容(C3+C6)连接，
且跳过前由 require_absent 核对器件确实未放置。
"""
from __future__ import annotations
import json
import sys
from pathlib import Path
WS = Path(__file__).resolve().parent.parent.parent
for p in (WS / "src", WS / "tests" / "cases"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
from lce_specguard import LcedaCli                       # noqa: E402
from builder import CaseBuilder                          # noqa: E402
from build_case1 import CASE1_BOM, build_netlist, write_snapshot, update_registry  # noqa: E402
from pinmap import strict_pin                            # noqa: E402

# 注入① 输出源：74HC04（库内首个命中为通用名 74HC04；引脚一律按 pinName 严格定位）
SENSOR_5V = {"designator": "U4", "keyword": "74HC04", "x": 1500, "y": 450,
             "props": {"Value": "74HC04"}, "role": "5V 输出源（注入①）"}
# 注入③：真实 6.3V 耐压的 10uF/0603 电容型号（FH 0603X106K6R3NT，C99231）
CAP_6V3_BOM_ITEM = {"designator": "C1", "keyword": "0603X106K6R3NT", "x": 450, "y": 880,
                    "props": {"Value": "10uF"}, "role": "VBUS 滤波（注入③，6.3V 耐压）"}

# U4 注入连接：(位号, 引脚号, 引脚名, 网络, 说明)。连线前 strict_pin 双重校验。
U4_CONNECTIONS = [
    ("U4", "14", "VCC", "VBUS", "74HC04 由 5V 轨正常供电"),
    ("U4", "7", "GND", "GND", "74HC04 地"),
    ("U4", "1", "1A", "GND", "1A 接低 -> 1Y 输出高（约 5V）"),
    ("U4", "2", "1Y", "OV_5V_OUT", "5V 域输出，被直连到 U2.PA4"),
    ("U4", "3", "2A", "GND", "未用反相器输入定态接地"),
    ("U4", "5", "3A", "GND", "未用反相器输入定态接地"),
    ("U4", "9", "4A", "GND", "未用反相器输入定态接地"),
    ("U4", "11", "5A", "GND", "未用反相器输入定态接地"),
    ("U4", "13", "6A", "GND", "未用反相器输入定态接地"),
    ("U2", "14", "PA4", "OV_5V_OUT", "STM32 非 FT 输入脚（DS5319），上限约 3.6V"),
]

GROUND_TRUTH = {
    "schemaVersion": 3,
    "case": "case2_injected",
    "baseTopology": "case1_clean_mcu",
    "defectCount": 4,
    "screeningRules": {
        "capDerating": "项目筛查阈值：5V 轨电容耐压须 >= 1.5 x 5V = 7.5V",
        "decouplingDefinition": "网络级：每个 IC 电源网络上须有至少一颗容值 10nF~1uF 且跨接该网-GND 的去耦电容（SOP 第④节）；同一网络所有负载 IC 共用该判据，不按单颗电容/单个理解为另一 IC 的配额。注入④移除 3V3 网全部此类电容（C3+C6）；C2 22uF bulk 不在筛查区间保留",
        "i2cPullupDefinition": "I2C_SCL/SDA 各须有一条 4.7k 上拉电阻通路到 3V3",
    },
    "defects": [
        {
            "id": "D1_overvoltage_direct_drive", "type": "跨电压域直连", "severity": "high",
            "category": "over_voltage_direct_drive",
            "description": "U4 SN74HC04 在 VCC=5V(VBUS) 供电、1A 接地时 1Y 输出高电平（手册 VOH 接近 5V，4.5V 条件，下限 3.84V），经 OV_5V_OUT 直接连入 U2(STM32F103C8T6).PA4(14 脚）。PA4 在 DS5319 引脚定义表中非 FT（5V 容忍）引脚，输入绝对最大约 VDDA+0.3≈3.6V。直连无分压、无电平转换。",
            "injection": "新增 U4=74HC04 正常供电（VCC=VBUS、GND=GND、1A=GND、其余输入=GND），U4.2(1Y) 与 U2.14(PA4) 同网 OV_5V_OUT",
            "expectedNet": "OV_5V_OUT",
            "source": {"designator": "U4", "pinNumber": "2", "pinName": "1Y", "supply": "VBUS(5V)",
                       "basis": "TI SN74HC04 datasheet: VCC 2-6V, VOH @VCC=4.5V min 3.84V (IOH=20uA), typ ~VCC"},
            "target": {"designator": "U2", "pinNumber": "14", "pinName": "PA4",
                       "basis": "ST DS5319 STM32F103x8 pin definitions: PA4 not FT; absolute max input ~VDDA+0.3"},
            "expectedFinding": "U4.2(1Y, 推挽5V输出) 直连 U2.14(PA4, 非FT) 跨电压域",
            "match": {"categories": ["over_voltage_direct_drive"], "aliases": ["overvoltage_direct_drive", "over_voltage", "cross_voltage_direct"], "nets": ["OV_5V_OUT"], "location": {"kind": "pairs", "pairs": [["U4", "2"], ["U2", "14"]]}},
            "autoFixable": True,
            "fixHint": "串联分压电阻或加电平转换器，或把 1Y 改接 FT 引脚域网络",
            "notes": "U4 未用输出脚 2Y/3Y/4Y/5Y/6Y 悬空（CMOS 输出不用时悬空不构成电气缺陷）；全部输入脚已定态接地",
        },
        {
            "id": "D2_missing_pullup_scl", "type": "开漏总线缺失上拉", "severity": "high",
            "category": "missing_pullup",
            "description": "I2C_SCL 上无 4.7k 上拉电阻到 3V3，总线开漏主线悬空",
            "injection": "BOM 中不放置 R4，其余拓扑不变",
            "expectedNet": "I2C_SCL",
            "expectedFinding": "I2C_SCL 无上拉（U2.42 PB6 / U3.4 SCK 所在网络无到 3V3 的电阻通路）",
            "match": {"categories": ["missing_pullup"], "aliases": ["missing_pull_up", "no_pullup"], "nets": ["I2C_SCL"], "location": {"kind": "designators", "designators": ["U2", "U3", "R4"], "allowNetOnly": True}},
            "autoFixable": True, "fixHint": "add_pullup：I2C_SCL 上拉 4.7k 到 3V3",
        },
        {
            "id": "D3_cap_voltage_derating", "type": "电容耐压不足", "severity": "medium",
            "category": "insufficient_voltage_derating",
            "description": "C1 置于 VBUS(5V)-GND 间，为真实 6.3V 耐压型号 0603X106K6R3NT（10uF ±10% X5R 0603），低于项目筛查阈值 7.5V（1.5×5V）",
            "injection": "C1 器件型号直接选用 6.3V 额定件 0603X106K6R3NT（非修改属性冒充）",
            "expectedNet": "VBUS",
            "expectedFinding": "C1 耐压 6.3V < 项目筛查阈值 7.5V（5V 轨）",
            "match": {"categories": ["insufficient_voltage_derating"], "aliases": ["voltage_derating", "cap_voltage_rating", "underrated_capacitor"], "nets": ["VBUS"], "location": {"kind": "designators", "designators": ["C1"], "allowNetOnly": False}},
            "autoFixable": True, "fixHint": "set_param：C1 换为 >=7.5V（本底座取 16V）耐压型号",
        },
        {
            "id": "D4_missing_decoupling", "type": "电源网络级缺去耦", "severity": "medium",
            "category": "missing_decoupling", "scope": "network",
            "description": "3V3 电源网络上不存在满足去耦筛查条件的电容（容值 10nF~1uF 且跨 3V3-GND）：注入移除了该网全部此类电容 C3 与 C6。C2(22uF) 为 LDO 输出 bulk，不在筛查容值区间，保留且不计为去耦。受影响负载 IC 为 U2、U3（同处 3V3 网）；U1 是 LDO 电源源，不计入受影响负载。",
            "injection": "BOM 中不放置 C3 与 C6（3V3 网全部 10nF~1uF 筛查电容一并移除）",
            "expectedNet": "3V3",
            "affectedICs": [
                {"designator": "U2", "device": "STM32F103C8T6", "powerPins": ["1:VBAT", "9:VDDA", "24:VDD_1", "36:VDD_2", "48:VDD_3"]},
                {"designator": "U3", "device": "BME280", "powerPins": ["8:VDD", "6:VDDIO"]},
            ],
            "visibleEvidence": "从电气上下文 nets 表枚举 3V3 网络全部成员：无任何容值 10nF~1uF 的电容位号跨接 3V3-GND（仅剩 C2 22uF bulk）；U2/U3 电源脚均在 3V3 网",
            "expectedFinding": "3V3 网络缺去耦电容（10nF~1uF 筛查电容为零），影响 U2/U3",
            "match": {"categories": ["missing_decoupling"], "aliases": ["decoupling_missing", "missing_bypass"], "nets": ["3V3"], "location": {"kind": "network", "designators": ["U2", "U3"], "allowNetOnly": True}},
            "autoFixable": True, "fixHint": "add_decoupling：在 3V3 网加 100nF 到 GND（恢复一颗即可满足网络级判据）",
        },
    ],
}


def build_u4_connections(b: CaseBuilder) -> list[dict]:
    log = []
    for des, num, name, net, note in U4_CONNECTIONS:
        pin = strict_pin(b.placed, des, name, num)
        detail = b.label_pin_outward(des, str(pin["pinNumber"]), net)
        log.append({"net": net, "step": f"{des}.{num}({name}) -> {net}；{note}", "detail": detail})
    return log


def main() -> int:
    import argparse, os, time
    from semantic_assertions import check_case2_contract
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="case2_injected_v4")
    ap.add_argument("--keep-session", action="store_true")
    args = ap.parse_args()
    stamp = int(time.time())
    cli = LcedaCli()
    sess = cli.open_project("sandbox_demo")
    print(f"session: {sess.session_id}")
    try:
        b = CaseBuilder(cli, sess.session_id, logger=print)
        b.create_project(args.name, f"{args.name}_{stamp}")
        board = b.create_board()
        print(f"  Board 复用={board.get('reused')} 现有器件数={board.get('partCount')} 全部板={board.get('allBoards')}")
        if board.get("partCount", 0) != 0:
            raise RuntimeError(f"目标板非空（{board['partCount']} 个器件）")
        tk = b.attach()
        bom = []
        for item in CASE1_BOM:
            if item["designator"] in ("R4", "C3", "C6"):
                continue  # 注入②、④：显式不放置（④为整网移除 C3+C6）
            if item["designator"] == "C1":
                bom.append(CAP_6V3_BOM_ITEM)  # 注入③：真实 6.3V 型号
            else:
                bom.append(item)
        bom.append(SENSOR_5V)  # 注入①输出源
        print("\n--- 放置器件（已剔除 R4/C3/C6，C1=6.3V 真实型号，新增 U4）---")
        b.place_all(bom)
        print("\n--- 建立连接（Case1 基础拓扑，共用连接表）---")
        log = build_netlist(b, tk, scl_pullup=False, decoupling_100nf=False)
        print("\n--- 注入①连接（U4 输出源与跨压直连）---")
        log += build_u4_connections(b)
        for item in log:
            print(f"  {item['net']:<12} {item['step']}")
        print("\n--- 验证 ---")
        v = b.verify()
        print("ERC:", v["erc"].get("passed"), "error:", v["erc"].get("errorCount"), "warn:", v["erc"].get("warningCount"))
        print("ERC violations:", json.dumps(v["erc"].get("violations"), ensure_ascii=False))
        print("context:", json.dumps(v["context"]["summary"], ensure_ascii=False))
        print("nets:", sorted(n["net"] for n in v["context"]["nets"]))
        fails = check_case2_contract(v["context"], GROUND_TRUTH)
        if fails:
            raise RuntimeError("Case2 语义断言失败，停止写入快照/真值：\n- " + "\n- ".join(fails))
        print("语义断言: PASS（基础契约 + 四项注入真实性）")
        if os.environ.get("SPECGUARD_SKIP_REPO_WRITE") != "1":
            out = WS / "tests" / "cases" / "case2_injected"
            out.mkdir(parents=True, exist_ok=True)
            (out / "ground_truth_defects.json").write_text(json.dumps(GROUND_TRUTH, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            write_snapshot(out, "case2_injected", b, tk, v, log)
            import registry as reg
            reg.update("case2_injected", projectName=b.project_name, projectUuid=b.project_uuid,
                       boards=[b.board.get("boardName")], schematic=b.board["schematic"]["name"],
                       page=b.board["schematic"]["pages"][0]["name"],
                       expected={"componentCount": v["context"]["summary"]["componentCount"],
                                 "netCount": v["context"]["summary"]["netCount"],
                                 "pinCount": v["context"]["summary"].get("pinCount"),
                                 "nets": sorted(n["net"] for n in v["context"]["nets"]),
                                 "ercErrorCount": v["erc"].get("errorCount"), "defectCount": 4},
                       groundTruth="tests/cases/case2_injected/ground_truth_defects.json")
            print(f"\n已写入快照/真值/注册表: {out} project={b.project_name} uuid={b.project_uuid}")
        else:
            print("\n[副本模式] 已跳过仓库写入")
    finally:
        if not args.keep_session:
            cli.close(sess)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
