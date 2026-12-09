#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Agent 闭环能力探测器（薄封装入口）。

定位
    本脚本**不再自带实现**，全部能力来自 `src/lce_specguard/`。
    它保留下来有三个作用：
        1. 评审期间一键复现底层探测证据（历史可追溯）
        2. 展示从「单体探测脚本」到「正式包结构」的代码演进轨迹
        3. 作为 src 底座的回归测试入口

演进轨迹
    v1（任务书 #002）本文件自包含 LcedaCli + AgentToolkit + 24 段内联 JS
    v2（任务书 #003）抽出为 src/lce_specguard/，本文件退化为薄封装

红线（由 src 底座统一强制，本文件不重复实现）
    - 不读写磁盘 .eprj3，全部经 CLI invoke
    - open 后轮询让出宏任务（每轮 sleep 400ms），防止饿死工程加载
    - 写入后双等待屏障 waitForPersistReady + waitForAllDocsConsistent
    - 引脚坐标只信 SCH_SourcePin.getGeometry()
    - ERC 判定解析明细，过滤 fatalError/error

用法
    python scripts/probe_agent_loop.py                    # 闭环探测（sandbox_demo）
    python scripts/probe_agent_loop.py --read-only        # 只读探测真实工程
    python scripts/probe_agent_loop.py --project "555呼吸灯板" --read-only
    python scripts/probe_agent_loop.py --emit-mcp-schema  # 只导出 MCP 工具定义
    python scripts/probe_agent_loop.py --keep-session
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WORKSPACE / "src"))

from lce_specguard import AgentToolkit, LcedaCli, TOOL_SCHEMAS   # noqa: E402
from lce_specguard.cli_bridge import CliError                     # noqa: E402
from lce_specguard.schemas import as_payload                      # noqa: E402

LOG_ROOT = WORKSPACE / "logs" / "agent_loop"
STATE_FILE = WORKSPACE / "tmp" / "lce_specguard" / "pending_cleanup.json"

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass

_LINES: list[str] = []


def log(msg: str = "") -> None:
    print(msg, flush=True)
    _LINES.append(msg)


def banner(title: str) -> None:
    log("")
    log("=" * 78)
    log(f"  {title}")
    log("=" * 78)


# ------------------------------------------------------------------ 工具定义导出

def emit_mcp_schema(path: Path) -> Path:
    """导出标准 MCP 工具定义（数据来自 src/lce_specguard/schemas.py）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(as_payload(), ensure_ascii=False, indent=2),
                    encoding="utf-8")
    return path


# ------------------------------------------------------------------ 探测主流程

def run_probe(project: str, *, read_only: bool, keep_session: bool) -> dict:
    report: dict = {"task": "agent_loop_probe",
                    "startedAt": datetime.now().isoformat(timespec="seconds")}

    banner("0. 环境基线")
    cli = LcedaCli()
    doctor = cli.doctor()
    mode = cli.mode()
    log(f"  doctor: {json.dumps(doctor, ensure_ascii=False)}")
    log(f"  mode  : {mode}")
    report["environment"] = {"doctor": doctor, "mode": mode, "cli": str(cli.exe)}

    sess = cli.open_project(project)
    log(f"  工程  : {sess.project_path}")
    log(f"  会话  : {sess.session_id}（无头）")
    report["session"] = {"id": sess.session_id, "project": sess.project_path}

    tk = AgentToolkit(sess, cli, logger=log)
    try:
        # ---- 1. 状态感知 ----
        banner("1. 全局状态感知：工程 / 文档定位")
        boot = tk.boot()
        log(f"  编辑器 {boot['editorVersion']}  isClient={boot['isClient']}  "
            f"halfOffline={boot['halfOffline']}")
        log(f"  工程 {boot['project']['name']} -> 原理图 "
            f"{tk.schematic_name}/{tk.page_name}，PCB {boot['pcbs'][0]['name']}")
        report["boot"] = boot
        report["identity"] = {
            "projectId": tk.project_id, "schematicName": tk.schematic_name,
            "pageName": tk.page_name, "pageUuid": tk.page_uuid, "pcbUuid": tk.pcb_uuid,
        }

        # ---- 2. 电气上下文（压缩读取）----
        banner("2. 电气上下文：器件画像 + 网络拓扑")
        raw = tk.sch_read()
        ctx = tk.extract_electrical_context()
        raw_size = len(json.dumps(raw, ensure_ascii=False))
        ctx_size = len(json.dumps(ctx, ensure_ascii=False))
        log(f"  器件 {ctx['summary']['componentCount']}，网络 {ctx['summary']['netCount']}，"
            f"引脚 {ctx['summary']['pinCount']}，悬空 {ctx['summary']['danglingPinCount']}")
        log(f"  上下文体积: 原始 {raw_size} B -> 压缩 {ctx_size} B "
            f"（-{(1 - ctx_size / raw_size) * 100:.1f}%）")
        report["electricalContext"] = {"summary": ctx["summary"],
                                       "rawBytes": raw_size, "ctxBytes": ctx_size}

        # ---- 3. PCB 读取 ----
        banner("3. PCB 读取：器件 / 焊盘 / 走线 / 过孔 / 板框")
        pcb = tk.pcb_read()
        counts = pcb["counts"]
        log(f"  器件 {counts['components']}，焊盘 {counts['pads']}，"
            f"走线 {counts['lines']}，过孔 {counts['vias']}，网络 {counts['nets']}")
        if pcb.get("outline") and pcb["outline"].get("bbox"):
            bb = pcb["outline"]["bbox"]
            log(f"  板框 bbox: ({bb['minX']}, {bb['minY']}) ~ ({bb['maxX']}, {bb['maxY']}) mil")
        report["pcbRead"] = {"counts": counts, "outline": pcb.get("outline")}

        # ---- 4. 基线规则检查 ----
        banner("4. 基线 ERC / DRC")
        base_erc = tk.erc_errors()
        base_drc = tk.drc_check()
        log(f"  ERC: passed={base_erc['passed']} error={base_erc['errorCount']} "
            f"warning={base_erc['warningCount']}（原始门禁={base_erc['rawGate']}）")
        log(f"  DRC: 门禁={base_drc['gatePassed']} "
            f"状态={base_drc['detailed'].get('state')} "
            f"违规={base_drc['detailed'].get('totalCount')}")
        report["baseline"] = {
            "erc": {k: base_erc[k] for k in ("passed", "errorCount", "warningCount", "rawGate")},
            "drc": {"gatePassed": base_drc["gatePassed"],
                    "state": base_drc["detailed"].get("state"),
                    "totalCount": base_drc["detailed"].get("totalCount")},
        }

        if read_only:
            banner("5. 只读模式：跳过全部写入 / 复验 / 回滚")
            log("  --read-only 已启用，本次只采集读取证据")
            report["readOnly"] = True
            return report

        # ---- 5. 原理图写入闭环 ----
        banner("5. 原理图写入：放器件 -> 改参数 -> 加导线/标签 -> 回读网表")
        tk.cleanup_probe_artifacts()
        dev = tk.sch_add_component("0603WAF5101T5E", 600, 400, "R901", {"Value": "5.1k"})
        log(f"  放置 {dev['designator']}  "
            f"pin1=({dev['pins'][0]['x']},{dev['pins'][0]['y']}) "
            f"pin2=({dev['pins'][1]['x']},{dev['pins'][1]['y']})")

        upd = tk.sch_update_component("R901", {"Value": "9.9k"})
        log(f"  改参数 Value: {upd['before'].get('Value')} -> {upd['after'].get('Value')}")

        pin1 = tk.resolve_pin_anchor("R901.1")
        pin2 = tk.resolve_pin_anchor("R901.2")
        w1 = tk.sch_add_wire([[pin1["x"], pin1["y"]], [pin1["x"] - 40, pin1["y"]]], "AGENT_GND")
        w2 = tk.sch_add_wire([[pin2["x"], pin2["y"]], [pin2["x"] + 40, pin2["y"]]], "AGENT_VCC")
        nl = tk.sch_add_net_label("AGENT_GND", pin1["x"] - 40, pin1["y"])
        log(f"  导线 {w1['primitiveId'][:8]} / {w2['primitiveId'][:8]}，"
            f"标签 {nl['net']}")

        after_ctx = tk.extract_electrical_context()
        r901 = next((c for c in after_ctx["components"] if c["designator"] == "R901"), None)
        log(f"  回读网表: R901 = {json.dumps([{'pin': p['pinNumber'], 'net': p['net']} for p in (r901 or {}).get('pins', [])], ensure_ascii=False)}")
        report["schWrite"] = {
            "component": dev["designator"],
            "valueAfter": upd["after"].get("Value"),
            "pins": (r901 or {}).get("pins"),
        }

        # ---- 6. 补丁闭环（含自动回滚）----
        banner("6. 补丁闭环：add_pullup -> 双屏障 -> ERC -> 自动回滚")
        patch = tk.apply_schematic_patch([{
            "op": "add_pullup", "at": "R901.1", "to": "VCC",
            "keyword": "0603WAF5101T5E", "value": "4.7k", "designator": "R902",
        }], rollback_after_verify=True)
        detail = patch["results"][0]["detail"]
        log(f"  锚点 ({detail['anchor']['x']},{detail['anchor']['y']}) "
            f"-> 电阻 {detail['resistor']['designator']} "
            f"近端 pin{detail['resistor']['nearPin']['number']}"
            f"({detail['resistor']['nearPin']['x']},{detail['resistor']['nearPin']['y']}) "
            f"远端 pin{detail['resistor']['farPin']['number']}"
            f"({detail['resistor']['farPin']['x']},{detail['resistor']['farPin']['y']}) "
            f"-> {detail['netFlag']['net']}")
        nl_after = patch.get("netlistAfter") or {}
        log(f"  补丁后网络: AGENT_SDA={nl_after.get('nets', {}).get('AGENT_SDA')} "
            f"VCC={nl_after.get('nets', {}).get('VCC')}")
        log(f"  ERC: error={patch['erc']['errorCount']} warn={patch['erc']['byType']}")
        log(f"  回滚: {json.dumps(patch.get('rolledBack', {}), ensure_ascii=False)}")
        report["patchLoop"] = {
            "detail": detail,
            "netlistAfter": nl_after.get("nets"),
            "erc": patch["erc"],
            "rolledBack": patch.get("rolledBack"),
            "ercAfterRollback": patch.get("ercAfterRollback"),
        }

        # ---- 7. 收尾清理 + 复验 ----
        banner("7. 收尾清理并复验（保证可反复干净复现）")
        cleaned = tk.cleanup_probe_artifacts()
        log(f"  清理: 器件 {cleaned['components']}，导线 {cleaned['wires']}，"
            f"标签 {cleaned['netLabels']}，符号 {cleaned['netFlags']}")
        final_erc = tk.erc_errors()
        final_drc = tk.drc_check()
        log(f"  ERC: passed={final_erc['passed']} error={final_erc['errorCount']}")
        log(f"  DRC: 状态={final_drc['detailed'].get('state')} "
            f"违规={final_drc['detailed'].get('totalCount')}")
        report["final"] = {
            "cleanup": cleaned,
            "erc": {k: final_erc[k] for k in ("passed", "errorCount", "warningCount")},
            "drc": {"state": final_drc["detailed"].get("state"),
                    "totalCount": final_drc["detailed"].get("totalCount")},
        }

    finally:
        report["trace"] = tk.trace_summary()
        report["finishedAt"] = datetime.now().isoformat(timespec="seconds")
        if keep_session:
            log(f"\n  保留会话：{sess.session_id}")
        else:
            try:
                cli.close(sess)
                log(f"\n  会话已关闭：{sess.session_id}")
                report["sessionClosed"] = True
            except CliError as exc:
                log(f"\n  会话关闭失败：{exc}")
                report["sessionClosed"] = False

    return report


def write_artifacts(report: dict) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = LOG_ROOT / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "run.log").write_text("\n".join(_LINES), encoding="utf-8")
    (LOG_ROOT / "last_run.log").write_text("\n".join(_LINES), encoding="utf-8")
    return out_dir


def main() -> int:
    ap = argparse.ArgumentParser(description="嘉立创EDA专业版 Agent 闭环能力探测（薄封装入口）")
    ap.add_argument("--project", default="sandbox_demo", help="工程名")
    ap.add_argument("--read-only", action="store_true",
                    help="只读取，不写入 / 不复验 / 不回滚")
    ap.add_argument("--keep-session", action="store_true", help="保留无头会话")
    ap.add_argument("--emit-mcp-schema", action="store_true", help="只导出 MCP 工具定义")
    ap.add_argument("--mcp-out", default=str(WORKSPACE / "docs" / "mcp_tools.generated.json"))
    args = ap.parse_args()

    if args.emit_mcp_schema:
        p = emit_mcp_schema(Path(args.mcp_out))
        print(f"MCP 工具定义已导出: {p}（{len(TOOL_SCHEMAS)} 个工具）")
        return 0

    report = run_probe(args.project, read_only=args.read_only,
                       keep_session=args.keep_session)
    out_dir = write_artifacts(report)

    banner("完成")
    log(f"  报告：{out_dir / 'report.json'}")
    log(f"  日志：{out_dir / 'run.log'}")
    trace = report.get("trace", {})
    log(f"  工具调用 {trace.get('calls')} 次，失败 {trace.get('failed')} 次，"
        f"总耗时 {trace.get('totalMs')} ms")
    return 0 if trace.get("failed", 0) == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
