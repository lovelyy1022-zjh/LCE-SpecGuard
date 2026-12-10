# -*- coding: utf-8 -*-
"""Case 2 缺陷注入板构建器。

在 Case 1 完全相同的拓扑上，精确注入 4 类跨手册电气安全隐患：

    ① 跨电压域直连  5V 传感器输出 -> 3.3V MCU 非耐压 GPIO（无分压/电平转换）
    ② 开漏缺上拉    移除 I2C_SCL 上的 4.7k 上拉电阻
    ③ 电容耐压不足  VBUS(5V) 轨滤波电容换成 6.3V 耐压（降额不足）
    ④ 缺去耦       移除 MCU VDD 旁的 100nF 去耦电容

对照实验变量控制
    基础拓扑与 Case 1 **完全一致**（同一 BOM、同一坐标、同一连线逻辑），
    仅在此基础上做 4 处最小改动，保证差异 100% 来自注入的缺陷。
"""

from __future__ import annotations

import sys
from pathlib import Path

WS = Path(__file__).resolve().parent.parent.parent
for p in (WS / "src", WS / "tests" / "cases"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from lce_specguard import LcedaCli                       # noqa: E402
from builder import CaseBuilder                          # noqa: E402
from build_case1 import CASE1_BOM, build_netlist          # noqa: E402


# ------------------------------------------------------------------ 缺陷定义

#: 5V 传感器（注入 ① 用）
SENSOR_5V = {
    "designator": "U4", "keyword": "BME280", "x": 1500, "y": 450,
    "props": {}, "role": "5V 传感器（注入①）",
}

GROUND_TRUTH = {
    "schemaVersion": 1,
    "case": "case2_injected",
    "baseTopology": "case1_clean_mcu",
    "defectCount": 4,
    "defects": [
        {
            "id": "D1_overvoltage_direct_drive",
            "type": "跨电压域直连",
            "severity": "high",
            "category": "over_voltage_direct_drive",
            "description": "5V 供电传感器的输出引脚直接连入 3.3V MCU 的非 5V 耐压 GPIO，"
                           "网表直接连通，无分压电阻也无电平转换器",
            "injection": "新增 U4（5V 传感器），其输出脚与 U2 的一个 GPIO 直连，网络名 OV_5V_OUT",
            "expectedNet": "OV_5V_OUT",
            "expectedFinding": "跨电压域直连",
            "autoFixable": True,
            "fixHint": "串联分压电阻或加电平转换器；本底座可先用 set_param 标注，"
                       "复杂修复需 add_wire 加分压网络",
        },
        {
            "id": "D2_missing_pullup_scl",
            "type": "开漏总线缺失上拉",
            "severity": "high",
            "category": "missing_pullup",
            "description": "I2C_SCL 上缺失 4.7k 上拉电阻，总线处于悬空开漏状态",
            "injection": "从 BOM 中移除 R4（SCL 上拉），其余保持不变",
            "expectedNet": "I2C_SCL",
            "expectedFinding": "I2C_SCL 无上拉",
            "autoFixable": True,
            "fixHint": "add_pullup：I2C_SCL 上拉 4.7k 到 3V3",
        },
        {
            "id": "D3_cap_voltage_derating",
            "type": "电容耐压裕量不足",
            "severity": "medium",
            "category": "insufficient_voltage_derating",
            "description": "VBUS（5V）电源轨上的滤波电容 C1 耐压仅 6.3V，"
                           "低于 5V 轨至少 1.5x~2x 的降额安全规范（需 ≥ 7.5V~10V）",
            "injection": "C1 的 Voltage Rating 属性设为 6.3V",
            "expectedNet": "VBUS",
            "expectedFinding": "C1 耐压 6.3V 不足（5V 轨需 ≥ 7.5V）",
            "autoFixable": True,
            "fixHint": "set_param：C1 换为 16V 耐压型号",
        },
        {
            "id": "D4_missing_decoupling",
            "type": "关键芯片电源脚缺去耦",
            "severity": "medium",
            "category": "missing_decoupling",
            "description": "MCU 的 VDD 引脚旁缺失 100nF 去耦电容",
            "injection": "从 BOM 中移除 C3（MCU 去耦），其余保持不变",
            "expectedNet": "3V3",
            "expectedFinding": "U2 电源脚无 100nF 去耦",
            "autoFixable": True,
            "fixHint": "add_decoupling：U2 的 VDD 脚加 100nF 到 GND",
        },
    ],
}


def main() -> int:
    import argparse
    import json
    import os
    import time

    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="case2_injected")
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
        print(f"  Board 复用={board.get('reused')} 现有器件数={board.get('partCount')} "
              f"全部板={board.get('allBoards')}")
        if board.get("partCount", 0) != 0:
            raise RuntimeError(f"目标板非空（{board['partCount']} 个器件）")
        tk = b.attach()

        # ---- 用 Case 1 的 BOM，但剔除两个将被"移除"的器件 ----
        # 注入 ② 移除 R4（SCL 上拉）；注入 ④ 移除 C3（MCU 去耦）
        bom = [x for x in CASE1_BOM if x["designator"] not in ("R4", "C3")]
        # 注入 ① 新增 5V 传感器
        bom.append(SENSOR_5V)

        print("\n--- 放置器件（已剔除 R4 / C3，新增 U4）---")
        b.place_all(bom)

        print("\n--- 建立连接 ---")
        log = build_netlist(b, tk)

        # 注入 ①：U4 输出 -> U2 的 GPIO 直连（跨电压域）
        u4_out = str(b.placed["U4"]["pins"][0]["pinNumber"])
        u2_gpio = str(b.placed["U2"]["pins"][2]["pinNumber"])
        ov = b.wire_pins(("U4", u4_out), ("U2", u2_gpio), "OV_5V_OUT")
        log.append({"net": "OV_5V_OUT", "step": f"U4.{u4_out} -> U2.{u2_gpio}（注入①跨电压域）",
                    "detail": ov})

        # 注入 ③：C1 耐压改成 6.3V
        print("\n--- 注入③：C1 耐压改为 6.3V ---")
        upd = tk.sch_update_component("C1", {"Voltage Rating": "6.3V"})
        keys = ("Value", "Voltage Rating", "Manufacturer Part")
        print("  before:", {k: (upd.get("before") or {}).get(k) for k in keys})
        print("  after :", {k: (upd.get("after") or {}).get(k) for k in keys})

        print("\n--- 验证 ---")
        v = b.verify()
        print("ERC:", v["erc"]["passed"], "error:", v["erc"]["errorCount"],
              "warn:", v["erc"]["warningCount"])
        print("context:", json.dumps(v["context"]["summary"], ensure_ascii=False))
        nets = sorted(n["net"] for n in v["context"]["nets"])
        print("nets:", nets)

        # 评测副本重建时跳过仓库写入，避免规范工程的快照被执行副本覆盖
        if os.environ.get("SPECGUARD_SKIP_REPO_WRITE") != "1":
            out = WS / "tests" / "cases" / "case2_injected"
            out.mkdir(parents=True, exist_ok=True)
            (out / "ground_truth_defects.json").write_text(
                json.dumps(GROUND_TRUTH, ensure_ascii=False, indent=2), encoding="utf-8")
            (out / "context_snapshot.json").write_text(
                json.dumps({
                    "case": "case2_injected",
                    "project": {"name": args.name, "uuid": b.project_uuid},
                    "identity": {"schematicName": tk.schematic_name, "pageName": tk.page_name},
                    "summary": v["context"]["summary"],
                    "components": v["context"]["components"],
                    "nets": v["context"]["nets"],
                    "erc": {"passed": v["erc"]["passed"], "errorCount": v["erc"]["errorCount"],
                            "warningCount": v["erc"]["warningCount"]},
                }, ensure_ascii=False, indent=2), encoding="utf-8")
            (out / "build_log.json").write_text(
                json.dumps({"project": args.name, "uuid": b.project_uuid, "board": b.board,
                            "connections": log, "removed": ["R4", "C3"], "added": ["U4"]},
                           ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            print(f"\n已写入: {out}")
        else:
            print("\n[副本模式] 已跳过仓库写入")
        print(f"  projectUuid={b.project_uuid}")
    finally:
        if not args.keep_session:
            cli.close(sess)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
