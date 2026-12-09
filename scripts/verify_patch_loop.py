# -*- coding: utf-8 -*-
"""apply_schematic_patch 真实闭环实测取证脚本。

在 tests/sandbox_demo 上验证「上拉电阻自动补全」这一复合操作：
    搜库选阻 -> getGeometry 取引脚坐标 -> add 放置电阻 -> addWire 连线
    -> addNetFlag 接电源 -> 双等待屏障 -> 回读网表确认连通 -> erc_check 复验

三种模式
    默认        执行并**保留**改动（用于展示补丁真实生效）
    --rollback  执行 -> 复验 -> 自动回滚 -> 再复验（取证用，工程保持干净）
    --dry-run   只做前置解析，不写任何图元

用法::

    python scripts/verify_patch_loop.py
    python scripts/verify_patch_loop.py --rollback
    python scripts/verify_patch_loop.py --dry-run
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

LOG_DIR = WORKSPACE / "logs" / "patch_loop"
_LINES: list[str] = []


def log(msg: str = "") -> None:
    print(msg, flush=True)
    _LINES.append(msg)


def banner(title: str) -> None:
    log("")
    log("=" * 76)
    log(f"  {title}")
    log("=" * 76)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default="sandbox_demo")
    ap.add_argument("--rollback", action="store_true", help="复验后自动回滚（取证模式）")
    ap.add_argument("--dry-run", action="store_true", help="只做前置解析")
    ap.add_argument("--keep-session", action="store_true")
    args = ap.parse_args()

    report: dict = {"task": "patch_loop_verify",
                    "startedAt": datetime.now().isoformat(timespec="seconds")}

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
        # ---- 1. 定位 + 建电气上下文 ----
        banner("1. 建立电气上下文")
        boot = tk.boot()
        log(f"  编辑器 {boot['editorVersion']}  工程 {boot['project']['name']}")
        log(f"  原理图 {tk.schematic_name}/{tk.page_name}  PCB {boot['pcbs'][0]['name']}")

        ctx = tk.extract_electrical_context()
        log(f"  器件 {ctx['summary']['componentCount']}，网络 {ctx['summary']['netCount']}，"
            f"引脚 {ctx['summary']['pinCount']}")
        report["context"] = ctx["summary"]

        # ---- 1.5 预清理：保证可反复干净复现 ----
        banner("1.5 预清理探测残留（位号 R9xx / 网络 AGENT_）")
        cleaned = tk.cleanup_probe_artifacts()
        log(f"  清理: 器件 {cleaned['components']}，导线 {cleaned['wires']}，"
            f"标签 {cleaned['netLabels']}，符号 {cleaned['netFlags']}")
        report["cleanup"] = cleaned

        # ---- 2. 放一个带符号的器件作为上拉锚点 ----
        banner("2. 准备锚点器件（沙箱为空板，先放一颗器件）")
        anchor_dev = tk.sch_add_component("0603WAF5101T5E", 600, 400, "R901",
                                          {"Value": "5.1k"})
        log(f"  放置 {anchor_dev['designator']}  primitiveId={anchor_dev['primitiveId']}")
        for p in anchor_dev["pins"]:
            log(f"    pin{p['pinNumber']} ({p['x']},{p['y']}) side={p['side']}")

        # ---- 3. 解析引脚锚点（坐标红线验证）----
        banner("3. 解析引脚真实锚点（只信 getGeometry）")
        pin2 = anchor_dev["pins"][1]
        anchor = tk.resolve_pin_anchor(f"{anchor_dev['designator']}.{pin2['pinNumber']}")
        log(f"  {anchor['designator']}.{anchor['pinNumber']} -> "
            f"({anchor['x']},{anchor['y']}) side={anchor['side']} net={anchor['net']}")
        report["anchor"] = anchor

        # ---- 4. 基线 ERC ----
        banner("4. 补丁前基线 ERC")
        base_erc = tk.erc_errors()
        log(f"  passed={base_erc['passed']} error={base_erc['errorCount']} "
            f"warning={base_erc['warningCount']}（原始门禁={base_erc['rawGate']}）")
        report["ercBefore"] = {k: base_erc[k] for k in
                               ("passed", "errorCount", "warningCount", "rawGate")}

        # ---- 5. 下发补丁 ----
        banner("5. 下发补丁：add_pullup（引脚外延 -> 上拉电阻 -> 接 VCC）")
        # 沙箱空板上锚点引脚本身没有网络，先给它挂一个网络标签，
        # 这样上拉电阻接上去之后才能从网表里看到真实的连通关系。
        seed = tk.sch_add_net_label("AGENT_SDA", pin2["x"], pin2["y"])
        log(f"  预置网络标签 {seed['net']} @ ({pin2['x']},{pin2['y']})")
        report["seedLabel"] = seed

        ops = [{
            "op": "add_pullup",
            "at": f"{anchor_dev['designator']}.{pin2['pinNumber']}",
            "to": "VCC",
            "keyword": "0603WAF5101T5E",
            "value": "4.7k",
            "designator": "R902",   # R9xx 号段专供探测，便于下次清理
        }]
        log(f"  operations = {json.dumps(ops, ensure_ascii=False)}")

        result = tk.apply_schematic_patch(
            ops,
            dry_run=args.dry_run,
            rollback_after_verify=args.rollback,
        )
        if args.dry_run:
            log(f"  [dry-run] {json.dumps(result, ensure_ascii=False)[:600]}")
            report["dryRun"] = result
            return 0

        log(f"  applied={result['applied']}  新建图元={json.dumps(result['created'], ensure_ascii=False)}")
        for r in result["results"]:
            log(f"    op{r['index']} {r['op']} ok={r['ok']}")
            if r.get("detail"):
                d = r["detail"]
                log(f"      anchor=({d['anchor']['x']},{d['anchor']['y']}) "
                    f"stubEnd={d['stubEnd']} resistor={d['resistor']['designator']} "
                    f"value={d['resistor']['value']} -> {d['netFlag']}")
        _b = result["barriers"]
        log(f"  双屏障: persist={_b.get('persist', {}).get('pendingDocs')} "
            f"consistent={_b.get('consistent', {}).get('ok')}")
        log(f"  ERC  : passed={result['erc']['gatePassed']} error={result['erc']['errorCount']} "
            f"warn={result['erc']['byType']}")
        log(f"  PCB 导入: {json.dumps(result['import'], ensure_ascii=False)[:160]}")
        report["patch"] = result

        # ---- 6. 回读网表确认连通 ----
        banner("6. 回读网表：确认上拉电阻真的连通")
        # 注意：rollback_after_verify 模式下回滚发生在补丁内部，
        # 所以这里必须用补丁在回滚前抓好的 netlistAfter，而不是重新读一次。
        nl = result.get("netlistAfter") or {}
        graph_rows = {d: pins for d, pins in (nl.get("components") or {}).items()
                      if d in ("R901", "R902")}
        log(f"  器件引脚网络: {json.dumps(graph_rows, ensure_ascii=False)}")
        nets_of_interest = {n: p for n, p in (nl.get("nets") or {}).items()
                            if n in ("AGENT_SDA", "VCC")}
        log(f"  相关网络拓扑: {json.dumps(nets_of_interest, ensure_ascii=False)}")
        report["netlistAfter"] = graph_rows
        report["netsAfter"] = nets_of_interest

        if args.rollback:
            banner("7. 取证模式：回滚后的 ERC")
            log(f"  回滚明细: {json.dumps(result.get('rolledBack', {}), ensure_ascii=False)}")
            log(f"  回滚后 ERC: {json.dumps(result.get('ercAfterRollback', {}), ensure_ascii=False)}")
        else:
            banner("7. 保留模式：记录最终状态后清理探测图元")
            final_erc = tk.erc_errors()
            log(f"  最终 ERC passed={final_erc['passed']} error={final_erc['errorCount']} "
                f"warning={final_erc['warningCount']}")
            report["ercAfter"] = {k: final_erc[k] for k in
                                  ("passed", "errorCount", "warningCount", "rawGate")}
            # 无论成功失败都清理，保证下次运行仍是干净基线
            cleaned2 = tk.cleanup_probe_artifacts()
            log(f"  收尾清理: 器件 {cleaned2['components']}，导线 {cleaned2['wires']}")
            report["cleanupFinal"] = cleaned2

    finally:
        report["trace"] = tk.trace_summary()
        log(f"\n  工具调用 {report['trace']['calls']} 次，"
            f"失败 {report['trace']['failed']} 次，"
            f"总耗时 {report['trace']['totalMs']} ms")

        if not args.keep_session:
            try:
                cli.close(sess)
                log(f"  会话已关闭: {sess.session_id}")
            except CliError as exc:
                log(f"  会话关闭失败: {exc}")

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_dir = LOG_DIR / stamp
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        (out_dir / "run.log").write_text("\n".join(_LINES), encoding="utf-8")
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        (LOG_DIR / "last_run.log").write_text("\n".join(_LINES), encoding="utf-8")
        log(f"  报告: {out_dir / 'report.json'}")

    return 0 if report.get("trace", {}).get("failed", 0) == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
