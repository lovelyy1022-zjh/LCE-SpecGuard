# -*- coding: utf-8 -*-
"""Case 1 基础合规基准板构建器。

拓扑
    Type-C 供电 + 3.3V LDO  ->  VBUS / 3V3 / GND
    MCU + I2C 传感器        ->  I2C_SDA / I2C_SCL（4.7k 上拉到 3V3）

所有器件型号均在本机系统库实测存在。
"""

from __future__ import annotations

import sys
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parent.parent.parent
if str(WORKSPACE / "src") not in sys.path:
    sys.path.insert(0, str(WORKSPACE / "src"))
if str(WORKSPACE / "tests" / "cases") not in sys.path:
    sys.path.insert(0, str(WORKSPACE / "tests" / "cases"))

from lce_specguard import LcedaCli                       # noqa: E402
from builder import CaseBuilder                          # noqa: E402


# ------------------------------------------------------------------ 器件

CASE1_BOM: list[dict] = [
    # --- Type-C 供电模块 ---
    {"designator": "J1", "keyword": "TYPE-C-31-M-12", "x": 120, "y": 600,
     "props": {}, "role": "USB-C 母座"},
    {"designator": "R1", "keyword": "0603WAF5101T5E", "x": 300, "y": 760,
     "props": {"Value": "5.1k", "Voltage Rating": "50V"}, "role": "CC1 下拉"},
    {"designator": "R2", "keyword": "0603WAF5101T5E", "x": 300, "y": 700,
     "props": {"Value": "5.1k", "Voltage Rating": "50V"}, "role": "CC2 下拉"},
    {"designator": "C1", "keyword": "CL10A106KP8NNNC", "x": 450, "y": 760,
     "props": {"Value": "10uF", "Voltage Rating": "16V"}, "role": "VBUS 滤波"},

    # --- 3.3V LDO ---
    {"designator": "U1", "keyword": "AMS1117-3.3", "x": 620, "y": 600,
     "props": {}, "role": "3.3V LDO"},
    {"designator": "C2", "keyword": "0603X106K100NT", "x": 760, "y": 760,
     "props": {"Value": "10uF", "Voltage Rating": "10V"}, "role": "3V3 输出滤波"},

    # --- MCU ---
    {"designator": "U2", "keyword": "STM32F103C8T6", "x": 950, "y": 600,
     "props": {}, "role": "3.3V MCU"},
    {"designator": "C3", "keyword": "0603B104K500NT", "x": 1100, "y": 760,
     "props": {"Value": "100nF", "Voltage Rating": "16V"}, "role": "MCU 去耦"},

    # --- I2C 传感器 ---
    {"designator": "U3", "keyword": "BME280", "x": 1300, "y": 600,
     "props": {}, "role": "3.3V I2C 传感器"},
    # 上拉电阻放到传感器下方较远处，避免与 I2C 走线几何重叠导致网络被合并
    {"designator": "R3", "keyword": "0603WAF4701T5E", "x": 1150, "y": 950,
     "props": {"Value": "4.7k", "Voltage Rating": "50V"}, "role": "SDA 上拉"},
    {"designator": "R4", "keyword": "0603WAF4701T5E", "x": 1350, "y": 950,
     "props": {"Value": "4.7k", "Voltage Rating": "50V"}, "role": "SCL 上拉"},
]


# ------------------------------------------------------------------ 连接
#
# 每个网络用「引脚对」或「引脚 + 网络标签」定义。
# 关键：连线前先 getGeometry 取真实坐标，builder.wire_pins 内部已保证。

def build_netlist(b: CaseBuilder, tk) -> list[dict]:
    """建立全部电气连接，返回每步的连接记录。"""
    log = []
    placed = b.placed

    hub: dict[str, tuple[float, float]] = {}

    def join_net(des: str, pin_num: str, net: str, step: str) -> None:
        p = tk.resolve_pin_anchor(f"{des}.{pin_num}")
        if net not in hub:
            res = b.stub_and_label((des, pin_num), net, (0, 120))
            hub[net] = tuple(res["end"])
            log.append({"net": net, "step": step + " (首点挂标签)", "detail": res})
        else:
            hx, hy = hub[net]
            pts = [[p["x"], p["y"]]]
            if p["x"] != hx and p["y"] != hy:
                pts.append([hx, p["y"]])
            pts.append([hx, hy])
            clean = [pts[0]]
            for q in pts[1:]:
                if q != clean[-1]:
                    clean.append(q)
            w = tk.sch_add_wire(clean, net)
            log.append({"net": net, "step": step + " (导线汇入)", "detail": w})



    def pin_of(designator: str, pin_name: str) -> str:
        """按引脚名/号在已放置器件里找 pinNumber。"""
        dev = placed[designator]
        for p in dev["pins"]:
            if str(p["pinNumber"]) == str(pin_name) or p.get("pinName") == pin_name:
                return str(p["pinNumber"])
        # 找不到就返回第一个
        return str(dev["pins"][0]["pinNumber"])

    # --- 1) CC1 / CC2 下拉到 GND ---
    for r in ("R1", "R2"):
        res = b.stub_and_label((r, pin_of(r, "2")), "GND", (0, -60))
        log.append({"net": "GND", "step": f"{r}.2 -> GND", "detail": res})

    # --- 2) VBUS：J1 的 VBUS 引脚 + C1 正端 + U1 输入脚，全部挂到同一网络 ---
    vbus_pins = [p for p in (placed.get("J1") or {}).get("pins", [])
                 if p.get("pinName") == "VBUS"]
    for p in vbus_pins[:1]:
        log.append({"net": "VBUS", "step": f"J1.{p['pinNumber']} label",
                    "detail": b.label_at_pin(("J1", str(p["pinNumber"])), "VBUS")})

    # C1 一端接 VBUS、另一端接 GND（由下面的 GND 循环处理另一端）
    if "C1" in placed:
        log.append({"net": "VBUS", "step": "C1.1 -> VBUS",
                    "detail": b.stub_and_label(("C1", pin_of("C1", "1")), "VBUS", (0, -100))})
    # U1（AMS1117）输入脚接 VBUS
    if "U1" in placed:
        log.append({"net": "VBUS", "step": "U1.3 -> VBUS",
                    "detail": b.stub_and_label(("U1", pin_of("U1", "3")), "VBUS", (0, -100))})

    # --- 3) 3V3 网络 ---
    log.append({"net": "3V3", "step": "U1.2 label",
                "detail": b.stub_and_label(("U1", pin_of("U1", "2")), "3V3", (120, 0))})
    log.append({"net": "3V3", "step": "C2 label",
                "detail": b.stub_and_label(("C2", pin_of("C2", "1")), "3V3", (0, 120))})

    # --- 3.5) MCU 与传感器供电：VDD/VDDA 接 3V3 ---
    # 关键：同一网络的多个引脚**不能各自挂标签**（坐标一撞就报网络冲突）。
    # 正确做法：第一个引脚挂标签，其余引脚用导线连到它，形成一棵星形汇流。
    for des in ("U2", "U3"):
        dev = placed.get(des)
        if not dev:
            continue
        for p in dev.get("pins", []):
            nm = str(p.get("pinName") or "").upper()
            if nm in ("VDD", "VDDA", "VCC", "AVDD"):
                join_net(des, str(p["pinNumber"]), "3V3", f"{des}.{p['pinNumber']}({nm}) -> 3V3")

    # --- 3.6) 去耦电容：C3 一端接 3V3（另一端由 GND 循环接 GND）---
    if "C3" in placed:
        join_net("C3", pin_of("C3", "1"), "3V3", "C3.1 -> 3V3 (MCU 去耦)")

    # --- 4) GND 网络：所有地脚汇流到同一个星形中心 ---
    for d in ("C1", "C2", "C3", "U2", "U3"):
        dev = placed.get(d)
        if not dev or not dev.get("pins"):
            continue
        # 优先按引脚名找 VSS/GND，找不到再退回最后一个引脚
        gpin = None
        for p in dev.get("pins", []):
            nm = str(p.get("pinName") or "").upper()
            if nm in ("VSS", "GND", "VSSA", "AGND", "EP", "GND_1"):
                gpin = str(p["pinNumber"])
                break
        if gpin is None:
            # 跳过已接到 3V3/VBUS 的引脚，取另一端作为地
            used = {p["pinNumber"] for p in dev.get("pins", [])
                    if p.get("net") in ("3V3", "VBUS")}
            cand = [p for p in dev.get("pins", [])
                    if str(p["pinNumber"]) not in used]
            gpin = str((cand or dev["pins"])[-1]["pinNumber"])
        join_net(d, gpin, "GND", f"{d}.{gpin} -> GND")

    # --- 5) I2C：U2 <-> U3 直连 + 上拉到 3V3 ---
    # 用引脚对引脚直连（网表必然同名），避免标签坐标互相干扰
    u2_pins = [str(p["pinNumber"]) for p in placed["U2"]["pins"]]
    u3_pins = [str(p["pinNumber"]) for p in placed["U3"]["pins"]]

    sda_wire = b.wire_pins(("U2", u2_pins[0]), ("U3", u3_pins[0]), "I2C_SDA")
    scl_wire = b.wire_pins(("U2", u2_pins[1]), ("U3", u3_pins[1]), "I2C_SCL")
    log.append({"net": "I2C_SDA", "step": "U2.SDA -> U3.SDA", "detail": sda_wire})
    log.append({"net": "I2C_SCL", "step": "U2.SCL -> U3.SCL", "detail": scl_wire})

    # 上拉：R3 接 SDA、R4 接 SCL。
    # 器件可能被故意移除（Case 2 的注入②就是删掉 R4），故逐个判断存在性。
    if "R3" in placed:
        log.append({"net": "3V3", "step": "R3.1 -> 3V3",
                    "detail": b.stub_and_label(("R3", pin_of("R3", "1")), "3V3", (0, 80))})
        log.append({"net": "I2C_SDA", "step": "R3.2 -> U2.SDA",
                    "detail": b.wire_pins(("R3", pin_of("R3", "2")),
                                          ("U2", u2_pins[0]), "I2C_SDA")})
    else:
        log.append({"net": "I2C_SDA", "step": "R3 已移除（无 SDA 上拉）", "detail": None})

    if "R4" in placed:
        log.append({"net": "3V3", "step": "R4.1 -> 3V3",
                    "detail": b.stub_and_label(("R4", pin_of("R4", "1")), "3V3", (0, 80))})
        log.append({"net": "I2C_SCL", "step": "R4.2 -> U2.SCL",
                    "detail": b.wire_pins(("R4", pin_of("R4", "2")),
                                          ("U2", u2_pins[1]), "I2C_SCL")})
    else:
        log.append({"net": "I2C_SCL", "step": "R4 已移除（无 SCL 上拉）", "detail": None})

    return log


def main() -> int:
    import argparse
    import json
    import os
    import time

    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="case1_clean_mcu")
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
        print("ERC:", v["erc"]["passed"], "error:", v["erc"]["errorCount"],
              "warn:", v["erc"]["warningCount"])
        print("context:", json.dumps(v["context"]["summary"], ensure_ascii=False))
        print("nets:", sorted(n["net"] for n in v["context"]["nets"]))

        # 评测副本重建时跳过仓库写入，避免规范工程的快照被执行副本覆盖
        if os.environ.get("SPECGUARD_SKIP_REPO_WRITE") != "1":
            out = WORKSPACE / "tests" / "cases" / "case1_clean_mcu"
            out.mkdir(parents=True, exist_ok=True)
            (out / "context.json").write_text(
                json.dumps(v["context"], ensure_ascii=False, indent=2), encoding="utf-8")
            (out / "build_log.json").write_text(
                json.dumps({"project": args.name, "uuid": b.project_uuid,
                            "board": b.board, "connections": log,
                            "erc": {k: v["erc"][k] for k in ("passed","errorCount","warningCount")}},
                           ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            print(f"\n已写入: {out}")
        else:
            print("\n[副本模式] 已跳过仓库写入")
    finally:
        if not args.keep_session:
            cli.close(sess)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())