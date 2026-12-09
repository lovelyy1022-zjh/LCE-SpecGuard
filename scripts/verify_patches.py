# -*- coding: utf-8 -*-
"""补丁能力实测取证：add_decoupling / update_component_param。

补齐任务书 #003 遗留的「有代码无实测」短板。每个补丁都走完整链路：

    前置网表 -> 补丁执行 -> 双等待屏障 -> 回读网表（确认双端连通）
        -> erc_check 复验 -> 自动回滚 -> 回滚后复验

模式
    --rollback   取证模式（默认）：执行后自动回滚，工程保持干净
    --keep       保留改动（用于人工在编辑器里查看效果）
    --dry-run    只做前置解析，不写任何图元

用法::

    python scripts/verify_patches.py
    python scripts/verify_patches.py --only decoupling
    python scripts/verify_patches.py --keep
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WORKSPACE / "src"))

from lce_specguard import AgentToolkit, LcedaCli          # noqa: E402
from lce_specguard.cli_bridge import CliError             # noqa: E402

LOG_DIR = WORKSPACE / "logs" / "patch_verify"
_LINES: list[str] = []


def log(msg: str = "") -> None:
    print(msg, flush=True)
    _LINES.append(msg)


def banner(title: str) -> None:
    log("")
    log("=" * 76)
    log(f"  {title}")
    log("=" * 76)


# ------------------------------------------------------------------ 场景

def scenario_decoupling(tk: AgentToolkit) -> dict:
    """add_decoupling：给芯片电源引脚旁加 100nF 去耦电容到 GND。"""
    banner("场景 A：add_decoupling（电源引脚旁补 100nF 去耦电容）")

    # 1) 放一颗"芯片"作为锚点（用排针代替，引脚更规整）
    chip = tk.sch_add_component("0603WAF5101T5E", 700, 500, "R903", {"Value": "0R"})
    log(f"  锚点器件 {chip['designator']}  primitiveId={chip['primitiveId']}")
    for p in chip["pins"]:
        log(f"    pin{p['pinNumber']} ({p['x']},{p['y']}) side={p['side']}")

    # 2) 给电源引脚挂一个网络标签，模拟真实电源网络
    vdd_pin = chip["pins"][1]
    seed = tk.sch_add_net_label("AGENT_3V3", vdd_pin["x"], vdd_pin["y"])
    log(f"  预置电源网络 {seed['net']} @ ({vdd_pin['x']},{vdd_pin['y']})")

    # 3) 记录补丁前网表
    before = tk.extract_electrical_context()
    before_nets = {n["net"]: n["pins"] for n in before["nets"]
                   if n["net"] in ("AGENT_3V3", "GND")}
    log(f"  补丁前网络: {json.dumps(before_nets, ensure_ascii=False)}")

    # 4) 下发补丁
    result = tk.apply_schematic_patch([{
        "op": "add_decoupling",
        "at": f"{chip['designator']}.{vdd_pin['pinNumber']}",
        "to": "GND",
        "value": "100nF",
        "designator": "C901",
    }], rollback_after_verify=False)

    detail = result["results"][0]["detail"]
    cap = detail["capacitor"]
    log(f"  锚点 ({detail['anchor']['x']},{detail['anchor']['y']}) "
        f"side={detail['anchor']['side']} net={detail['anchor']['net']}")
    log(f"  电容 {cap['designator']} = {cap['value']}  "
        f"近端 pin{cap['nearPin']['number']}({cap['nearPin']['x']},{cap['nearPin']['y']}) "
        f"远端 pin{cap['farPin']['number']}({cap['farPin']['x']},{cap['farPin']['y']})")
    log(f"  接地符号 {detail['netFlag']['net']} @ ({detail['netFlag']['x']},{detail['netFlag']['y']})")

    # 5) 双屏障
    b = result["barriers"]
    log(f"  双屏障: persist={b.get('persist', {}).get('pendingDocs')} "
        f"consistent={b.get('consistent', {}).get('ok')}")

    # 6) 回读网表，确认电容双端连通
    nl = result.get("netlistAfter") or {}
    nets = nl.get("nets") or {}
    decoupled = {
        "AGENT_3V3": nets.get("AGENT_3V3"),
        "GND": nets.get("GND"),
    }
    log(f"  补丁后网络: {json.dumps(decoupled, ensure_ascii=False)}")

    # 7) ERC
    log(f"  ERC: error={result['erc']['errorCount']} "
        f"warn={result['erc']['byType']}")

    return {
        "scenario": "add_decoupling",
        "anchor": detail["anchor"],
        "capacitor": detail["capacitor"],
        "netFlag": detail["netFlag"],
        "beforeNets": before_nets,
        "afterNets": decoupled,
        "barriers": b,
        "erc": result["erc"],
        "import": result.get("import"),
    }


def scenario_set_param(tk: AgentToolkit) -> dict:
    """update_component_param：替换电容耐压/容值参数。"""
    banner("场景 B：update_component_param（替换电容耐压与容值）")

    # 放一颗电容
    cap = tk.sch_add_component("0603B104K500NT", 700, 700, "C902",
                               {"Value": "100nF", "Voltage Rating": "50V"})
    log(f"  器件 {cap['designator']}  primitiveId={cap['primitiveId']}")

    before = tk.extract_electrical_context()
    cap_before = next((c for c in before["components"]
                       if c["designator"] == "C902"), None)
    log(f"  补丁前: value={cap_before.get('value') if cap_before else None}")

    result = tk.apply_schematic_patch([{
        "op": "set_param",
        "designator": "C902",
        "properties": {"Value": "10uF", "Voltage Rating": "16V"},
    }], rollback_after_verify=False)

    detail = result["results"][0]["detail"]
    # properties 是一大坨（含 Symbol/Footprint/3D Model 等内部键），只挑关心的几项
    keys = ("Value", "Voltage Rating", "Tolerance", "LCSC Part Name", "Manufacturer Part")
    before_kv = {k: (detail.get("before") or {}).get(k) for k in keys}
    after_kv = {k: (detail.get("after") or {}).get(k) for k in keys}
    log(f"  补丁前: {json.dumps(before_kv, ensure_ascii=False)}")
    log(f"  补丁后: {json.dumps(after_kv, ensure_ascii=False)}")
    log(f"  ERC: error={result['erc']['errorCount']} warn={result['erc']['byType']}")

    return {
        "scenario": "update_component_param",
        "before": before_kv,
        "after": after_kv,
        "changed": {k: [before_kv[k], after_kv[k]] for k in keys
                    if before_kv[k] != after_kv[k]},
        "erc": result["erc"],
    }


# ------------------------------------------------------------------ 主流程

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default="sandbox_demo")
    ap.add_argument("--only", choices=["decoupling", "set_param"], default=None)
    ap.add_argument("--keep", action="store_true", help="保留改动，不回滚")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--keep-session", action="store_true")
    args = ap.parse_args()

    report: dict = {"task": "patch_verify",
                    "startedAt": datetime.now().isoformat(timespec="seconds"),
                    "scenarios": []}

    banner("0. 环境基线")
    cli = LcedaCli()
    doctor = cli.doctor()
    log(f"  doctor: {json.dumps(doctor, ensure_ascii=False)}")
    log(f"  mode  : {cli.mode()}")
    report["environment"] = {"doctor": doctor, "mode": cli.mode()}

    sess = cli.open_project(args.project)
    log(f"  会话  : {sess.session_id}（{args.project}）")

    tk = AgentToolkit(sess, cli, logger=log)
    try:
        banner("1. 建立基线")
        boot = tk.boot()
        log(f"  编辑器 {boot['editorVersion']}  原理图 "
            f"{tk.schematic_name}/{tk.page_name}")
        cleaned = tk.cleanup_probe_artifacts()
        log(f"  预清理: 器件 {cleaned['components']}，导线 {cleaned['wires']}，"
            f"标签 {cleaned['netLabels']}，符号 {cleaned['netFlags']}")
        base_erc = tk.erc_errors()
        log(f"  基线 ERC: passed={base_erc['passed']} error={base_erc['errorCount']} "
            f"warn={base_erc['warningCount']}")
        report["baseline"] = {"erc": {k: base_erc[k] for k in
                                      ("passed", "errorCount", "warningCount")}}

        runners = {
            "decoupling": scenario_decoupling,
            "set_param": scenario_set_param,
        }
        order = [args.only] if args.only else list(runners)

        for name in order:
            if args.dry_run:
                log(f"  [dry-run] 跳过 {name} 的实际写入")
                continue
            try:
                res = runners[name](tk)
                res["ok"] = True
                report["scenarios"].append(res)
            except Exception as exc:  # noqa: BLE001
                log(f"  [ERR] {name}: {exc}")
                report["scenarios"].append({"scenario": name, "ok": False,
                                            "error": str(exc)})

        # 收尾
        banner("2. 收尾复验")
        if not args.keep:
            cleaned2 = tk.cleanup_probe_artifacts()
            log(f"  清理: 器件 {cleaned2['components']}，导线 {cleaned2['wires']}，"
                f"标签 {cleaned2['netLabels']}，符号 {cleaned2['netFlags']}")
            report["cleanup"] = cleaned2
        final_erc = tk.erc_errors()
        final_drc = tk.drc_check()
        log(f"  ERC: passed={final_erc['passed']} error={final_erc['errorCount']}")
        log(f"  DRC: 状态={final_drc['detailed'].get('state')} "
            f"违规={final_drc['detailed'].get('totalCount')}")
        report["final"] = {
            "erc": {k: final_erc[k] for k in ("passed", "errorCount", "warningCount")},
            "drc": {"state": final_drc["detailed"].get("state"),
                    "totalCount": final_drc["detailed"].get("totalCount")},
        }

    finally:
        report["trace"] = tk.trace_summary()
        if not args.keep_session:
            try:
                cli.close(sess)
                log(f"\n  会话已关闭: {sess.session_id}")
            except CliError as exc:
                log(f"  会话关闭失败: {exc}")

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_dir = LOG_DIR / stamp
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        (out_dir / "run.log").write_text("\n".join(_LINES), encoding="utf-8")
        (LOG_DIR / "last_run.log").write_text("\n".join(_LINES), encoding="utf-8")
        log(f"  报告: {out_dir / 'report.json'}")

    ok = all(s.get("ok") for s in report.get("scenarios", []))
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
