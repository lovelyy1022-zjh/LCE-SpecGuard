# -*- coding: utf-8 -*-
"""Case 1 基础合规基准板构建器（任务书 01 已修复版）。

拓扑
    Type-C 供电 + 3.3V LDO  ->  VBUS / 3V3 / GND
    MCU + I2C 传感器        ->  I2C_SDA / I2C_SCL（4.7k 上拉到 3V3）

引脚规则（禁止猜测）
    每条连接在本文件 CONNECTIONS 里写死 (位号, 引脚号, 引脚名) -> 网络。
    定位引脚统一走 pinmap.strict_pin：引脚缺失、引脚号与引脚名不符、
    同名多脚未用引脚号区分时立即抛 PinMapError 停止构建。
    不存在按 pins[0]/pins[1]/[-1] 选脚，也不存在找不到就退回首/末脚。

器件依据
    - U2 STM32F103C8T6: 全部 VDD_*/VDDA/VBAT->3V3, VSS_*/VSSA->GND；
      I2C1 功能脚 PB6=SCL(42)/PB7=SDA(43)；BOOT0->GND 从主闪存启动。
    - U3 BME280: VDD(8)/VDDIO(6)->3V3, GND(1,7)->GND；CSB(2) 接高进 I2C 模式，
      SDO(5) 接 GND 选地址 0x76，SDI(3)=SDA、SCK(4)=SCL。
    - U1 AMS1117-3.3: VIN(3)=VBUS, ADJ(1)=GND（固定电压输出模式）, VOUT(2,4)=3V3。
    - J1 TYPE-C-31-M-12: 两个 VBUS 与两个 GND 脚全接；CC1/CC2 各经 5.1k 独立接地。
"""
from __future__ import annotations
import json
import sys
from pathlib import Path
WORKSPACE = Path(__file__).resolve().parent.parent.parent
for p in (WORKSPACE / "src", WORKSPACE / "tests" / "cases"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
from lce_specguard import LcedaCli                       # noqa: E402
from builder import CaseBuilder                          # noqa: E402
from pinmap import strict_pin, require_absent            # noqa: E402

CASE1_BOM: list[dict] = [
    {"designator": "J1", "keyword": "TYPE-C-31-M-12", "x": 120, "y": 600, "props": {}, "role": "USB-C 母座"},
    {"designator": "R1", "keyword": "0603WAF5101T5E", "x": 300, "y": 760, "props": {"Value": "5.1k", "Voltage Rating": "50V"}, "role": "CC1 下拉"},
    {"designator": "R2", "keyword": "0603WAF5101T5E", "x": 300, "y": 700, "props": {"Value": "5.1k", "Voltage Rating": "50V"}, "role": "CC2 下拉"},
    {"designator": "C1", "keyword": "CL10A106KP8NNNC", "x": 450, "y": 880, "props": {"Value": "10uF", "Voltage Rating": "16V"}, "role": "VBUS 滤波"},  # 不与 R1 同行：避免两颗器件相对引脚的 stub 在同一水平线上重叠短接（v4 实测教训）
    {"designator": "U1", "keyword": "AMS1117-3.3", "x": 620, "y": 600, "props": {}, "role": "3.3V LDO"},
    # C2=LDO 输出 bulk 电容 22uF：实际选用 U1=YONGYUTAI AMS1117-3.3(C2891839)，其手册未给出
    # 输出电容要求；同系列国睿微 AMS1117 Ver1.2 手册要求可调版至少 22uF 钽电容、固定版可用更小
    # 电容，经典 AMS 数据手册要求输出 22uF。10uF 对实际料号依据不足，故按 22uF 推荐配置选型
    # （0603X226M100CT：22uF ±20% X5R 0603 10V）。详见 docs/scoring_alignment_report.md。
    {"designator": "C2", "keyword": "0603X226M100CT", "x": 760, "y": 760, "props": {"Value": "22uF", "Voltage Rating": "10V"}, "role": "LDO 输出 bulk(22uF)"},
    {"designator": "U2", "keyword": "STM32F103C8T6", "x": 950, "y": 600, "props": {}, "role": "3.3V MCU"},
    {"designator": "C3", "keyword": "0603B104K500NT", "x": 1100, "y": 760, "props": {"Value": "100nF", "Voltage Rating": "16V"}, "role": "MCU 去耦"},
    {"designator": "U3", "keyword": "BME280", "x": 1300, "y": 600, "props": {}, "role": "3.3V I2C 传感器"},
    {"designator": "C6", "keyword": "0603B104K500NT", "x": 1450, "y": 760, "props": {"Value": "100nF", "Voltage Rating": "16V"}, "role": "传感器去耦"},
    {"designator": "R3", "keyword": "0603WAF4701T5E", "x": 1150, "y": 950, "props": {"Value": "4.7k", "Voltage Rating": "50V"}, "role": "SDA 上拉"},
    {"designator": "R4", "keyword": "0603WAF4701T5E", "x": 1350, "y": 950, "props": {"Value": "4.7k", "Voltage Rating": "50V"}, "role": "SCL 上拉"},
]

# (位号, 引脚号, 引脚名, 网络, 说明)。引脚号仅在同名多脚时用于区分/交叉核对，双重校验。
CONNECTIONS: list[tuple[str, str, str, str, str]] = [
    ("J1", "A4B9", "VBUS", "VBUS", "USB-C VBUS 脚 A"),
    ("J1", "B4A9", "VBUS", "VBUS", "USB-C VBUS 脚 B"),
    ("J1", "A1B12", "GND", "GND", "USB-C GND 脚 A"),
    ("J1", "B1A12", "GND", "GND", "USB-C GND 脚 B"),
    ("J1", "A5", "CC1", "CC1", "CC1 经 R1 独立接地"),
    ("J1", "B5", "CC2", "CC2", "CC2 经 R2 独立接地"),
    ("R1", "1", "1", "CC1", "CC1 下拉上端"),
    ("R1", "2", "2", "GND", "CC1 下拉接地"),
    ("R2", "1", "1", "CC2", "CC2 下拉上端"),
    ("R2", "2", "2", "GND", "CC2 下拉接地"),
    ("C1", "1", "1", "VBUS", "VBUS 输入滤波"),
    ("C1", "2", "2", "GND", ""),
    ("U1", "3", "VIN", "VBUS", "AMS1117 输入"),
    ("U1", "1", "ADJ(GND)", "GND", "固定 3.3V 输出时 ADJ 接地"),
    ("U1", "2", "VOUT", "3V3", "AMS1117 输出（引出脚）"),
    ("U1", "4", "VOUT", "3V3", "AMS1117 输出（衬底/tab 脚）"),
    ("C2", "1", "1", "3V3", "LDO 输出滤波"),
    ("C2", "2", "2", "GND", ""),
    ("U2", "1", "VBAT", "3V3", "备份域电源接 3V3"),
    ("U2", "9", "VDDA", "3V3", "模拟电源"),
    ("U2", "24", "VDD_1", "3V3", ""),
    ("U2", "36", "VDD_2", "3V3", ""),
    ("U2", "48", "VDD_3", "3V3", ""),
    ("U2", "8", "VSSA", "GND", "模拟地"),
    ("U2", "23", "VSS_1", "GND", ""),
    ("U2", "35", "VSS_2", "GND", ""),
    ("U2", "47", "VSS_3", "GND", ""),
    ("U2", "42", "PB6", "I2C_SCL", "STM32 I2C1_SCL"),
    ("U2", "43", "PB7", "I2C_SDA", "STM32 I2C1_SDA"),
    ("U2", "44", "BOOT0", "GND", "BOOT0 拉低：主闪存启动"),
    ("C3", "1", "1", "3V3", "MCU 本地去耦（项目定义）"),
    ("C3", "2", "2", "GND", ""),
    ("U3", "8", "VDD", "3V3", "BME280 主电源"),
    ("U3", "6", "VDDIO", "3V3", "BME280 IO 电源"),
    ("U3", "1", "GND", "GND", "BME280 地脚 1"),
    ("U3", "7", "GND", "GND", "BME280 地脚 2"),
    ("U3", "2", "CSB", "3V3", "CSB 拉高 = I2C 模式选择"),
    ("U3", "5", "SDO", "GND", "SDO(AD0) 接低 = I2C 地址 0x76"),
    ("U3", "3", "SDI", "I2C_SDA", "I2C 模式下 SDI=SDA"),
    ("U3", "4", "SCK", "I2C_SCL", "I2C 模式下 SCK=SCL"),
    ("C6", "1", "1", "3V3", "传感器本地去耦"),
    ("C6", "2", "2", "GND", ""),
    ("R3", "1", "1", "3V3", "SDA 上拉上端"),
    ("R3", "2", "2", "I2C_SDA", ""),
    ("R4", "1", "1", "3V3", "SCL 上拉上端"),
    ("R4", "2", "2", "I2C_SCL", ""),
]

# Case 2 注入时按位号整组跳过的连接（只能经 build_case2 显式参数触发）
# 任务书 02：D4 为网络级缺陷——decoupling_100nf=False 表示 3V3 网上全部满足去耦筛查条件的
# 100nF 电容（C3 与 C6）都不放置，C2(22uF bulk，不在筛查容值区间)保留。
INJECTION_SKIP_BY_DESIGNATOR = {"R4": "注入② SCL 上拉缺失",
                                "C3": "注入④ 3V3 网去耦缺失(C3)",
                                "C6": "注入④ 3V3 网去耦缺失(C6)"}
DECOUPLING_100NF_DESIGNATORS = ("C3", "C6")


def build_netlist(b: CaseBuilder, tk, *, scl_pullup: bool = True,
                  decoupling_100nf: bool = True) -> list[dict]:
    """按 CONNECTIONS 逐条用网络标签连网；每个引脚先严格校验后才连线。"""
    if not scl_pullup:
        require_absent(b.placed, "R4", INJECTION_SKIP_BY_DESIGNATOR["R4"])
    if not decoupling_100nf:
        for des in DECOUPLING_100NF_DESIGNATORS:
            require_absent(b.placed, des, INJECTION_SKIP_BY_DESIGNATOR[des])
    log: list[dict] = []
    for des, num, name, net, note in CONNECTIONS:
        if des == "R4" and not scl_pullup:
            continue
        if des in DECOUPLING_100NF_DESIGNATORS and not decoupling_100nf:
            continue
        if des not in b.placed:
            raise RuntimeError(f"连接表要求器件 {des}，但未被放置（构建流程错误）")
        pin = strict_pin(b.placed, des, name, num)  # getGeometry 引脚双重校验
        detail = b.label_pin_outward(des, str(pin["pinNumber"]), net)
        log.append({"net": net, "step": f"{des}.{num}({name}) -> {net}" + (f"；{note}" if note else ""),
                    "detail": detail})
    return log


def write_snapshot(out_dir: Path, case: str, b: CaseBuilder, tk, v: dict, log: list) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "case": case,
        "project": {"name": b.project_name, "uuid": b.project_uuid},
        "identity": {"schematicName": tk.schematic_name, "pageName": tk.page_name},
        "summary": v["context"]["summary"],
        "components": v["context"]["components"],
        "nets": v["context"]["nets"],
        "erc": {"passed": v["erc"].get("passed"), "errorCount": v["erc"].get("errorCount"),
                "warningCount": v["erc"].get("warningCount"),
                "errors": v["erc"].get("errors"), "warnings": v["erc"].get("warnings")},
    }
    (out_dir / "context_snapshot.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "build_log.json").write_text(json.dumps({
        "project": b.project_name, "uuid": b.project_uuid, "board": b.board,
        "connections": log,
        "erc": {k: v["erc"].get(k) for k in ("passed", "errorCount", "warningCount", "errors", "warnings")},
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def update_registry(case: str, b: CaseBuilder, v: dict) -> None:
    import registry as reg
    ctx = v["context"]
    reg.update(case, projectName=b.project_name, projectUuid=b.project_uuid,
               boards=[b.board.get("boardName")], schematic=b.board["schematic"]["name"],
               page=b.board["schematic"]["pages"][0]["name"],
               expected={"componentCount": ctx["summary"]["componentCount"],
                         "netCount": ctx["summary"]["netCount"],
                         "pinCount": ctx["summary"].get("pinCount"),
                         "nets": sorted(n["net"] for n in ctx["nets"]),
                         "ercErrorCount": v["erc"].get("errorCount"),
                         "defectCount": 0})


def main() -> int:
    import argparse, json, os, time
    from semantic_assertions import check_case1_contract
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="case1_clean_mcu_v6")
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
            raise RuntimeError(f"目标板非空（{board['partCount']} 个器件），拒绝在其上搭建")
        tk = b.attach()
        print("\n--- 放置器件 ---")
        b.place_all(CASE1_BOM)
        print("\n--- 建立连接 ---")
        log = build_netlist(b, tk)
        for item in log:
            print(f"  {item['net']:<10} {item['step']}")
        print("\n--- 验证 ---")
        v = b.verify()
        print("ERC:", v["erc"].get("passed"), "error:", v["erc"].get("errorCount"), "warn:", v["erc"].get("warningCount"))
        print("ERC violations:", json.dumps(v["erc"].get("violations"), ensure_ascii=False))
        print("context:", json.dumps(v["context"]["summary"], ensure_ascii=False))
        print("nets:", sorted(n["net"] for n in v["context"]["nets"]))
        fails = check_case1_contract(v["context"])
        if fails:
            raise RuntimeError("Case1 语义断言失败，停止写入快照：\n- " + "\n- ".join(fails))
        print("语义断言: PASS（全部", len(CONNECTIONS), "条连接契约）")
        if os.environ.get("SPECGUARD_SKIP_REPO_WRITE") != "1":
            out = WORKSPACE / "tests" / "cases" / "case1_clean_mcu"
            write_snapshot(out, "case1_clean_mcu", b, tk, v, log)
            update_registry("case1_clean_mcu", b, v)
            print(f"\n已写入快照与注册表: {out} project={b.project_name}")
        else:
            print("\n[副本模式] 已跳过仓库写入")
    finally:
        if not args.keep_session:
            cli.close(sess)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
