#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
嘉立创EDA专业版 (lceda-pro) CLI 冒烟测试 / Smoke Test
任务书 #001

验证项:
  1. doctor 桥接连通性
  2. open 打开/新建空白测试工程, 取得 session id
  3. invoke 执行最小 Source API 操作 (写入一条带网络名的导线), 校验返回信封 ok:true
  4. 显式调用两个异步等待屏障并计时:
       - SCH_SourceDocument.waitForPersistReady   (磁盘落盘屏障)
       - SCH_Document.waitForAllDocsConsistent    (画布/读模型一致性屏障)

红线遵守:
  - 全程不直接读写 .eprj3 文件, 一切工程修改走 CLI invoke + Source API
  - 不使用固定 sleep 代替等待屏障
  - 不推算引脚坐标 (本测试不涉及引脚几何)

用法:
  python scripts/smoke_test.py
  python scripts/smoke_test.py --keep-session   # 保留会话便于人工观察
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

# ---------------------------------------------------------------- 常量

CLI = Path(r"D:\lceda-pro\lceda-pro.exe")
WORKSPACE = Path(__file__).resolve().parent.parent
TMP = WORKSPACE / "tmp" / "smoke"
LOG_DIR = WORKSPACE / "logs"

PROJECTS_ROOT = Path(os.path.expanduser(r"~\Documents\LCEDA-Pro\projects"))
PROJECT_NAME = "sandbox_demo"
PROJECT_DIR = PROJECTS_ROOT / PROJECT_NAME
PROJECT_FILE = PROJECT_DIR / f"{PROJECT_NAME}.eprj3"

NET_PREFIX = "SMOKE_TEST"

# ---------------------------------------------------------------- 输出

# Windows 控制台默认 GBK, 统一改为 UTF-8, 避免中文乱码
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass

_LOG_LINES: list[str] = []


def log(msg: str = "") -> None:
    print(msg, flush=True)
    _LOG_LINES.append(msg)


def banner(title: str) -> None:
    log("")
    log("=" * 68)
    log(f"  {title}")
    log("=" * 68)


# ---------------------------------------------------------------- CLI 调用

def run_cli(args: list[str], timeout: int = 180) -> dict:
    """执行 lceda-pro 子命令, 返回解析后的 JSON 信封。

    PowerShell 无法捕获本程序 stdout, 但 Python subprocess 可以正常捕获。
    """
    cmd = [str(CLI), *args]
    proc = subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=timeout,
    )
    raw = (proc.stdout or "").strip()
    if not raw:
        raise RuntimeError(
            f"CLI 无输出 (rc={proc.returncode}): {' '.join(args)}\nstderr: {proc.stderr}"
        )
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"CLI 输出非 JSON: {raw[:500]}") from exc


def invoke(session: str, code: str, name: str, timeout: int = 180000) -> dict:
    """以 --code-file 方式执行一段异步函数体, 返回 invoke 信封。"""
    TMP.mkdir(parents=True, exist_ok=True)
    code_file = TMP / f"{name}.js"
    code_file.write_text(code, encoding="utf-8")
    return run_cli(
        ["invoke", "--session", session,
         "--code-file", str(code_file).replace("\\", "/"),
         "--timeout", str(timeout)],
        timeout=timeout // 1000 + 60,
    )


def must_ok(envelope: dict, what: str) -> dict:
    if not envelope.get("ok"):
        err = envelope.get("error", {})
        raise RuntimeError(f"{what} 失败: {err.get('code')} - {err.get('message')}")
    return envelope.get("value") or {}


# ---------------------------------------------------------------- 测试步骤

def step_doctor() -> dict:
    banner("步骤 1 / doctor - 桥接连通性")
    env = run_cli(["doctor"])
    log(f"完整 JSON 信封: {json.dumps(env, ensure_ascii=False)}")
    value = must_ok(env, "doctor")
    if not value.get("connected"):
        raise RuntimeError(
            "connected:false - 嘉立创EDA专业版桌面客户端未运行。"
            "请人工手动启动客户端后重新运行本脚本。"
        )
    log(f"  endpoint      : {value.get('endpoint')}")
    log(f"  connected     : {value.get('connected')}")
    log(f"  bridgeVersion : {value.get('bridgeVersion')}")
    log(f"  versionMatch  : {value.get('versionMatch')}")
    return value


def step_ensure_project() -> None:
    """确保沙盒工程存在。仅检查目录是否存在, 绝不读取 .eprj3 内容。"""
    banner("步骤 2 / 准备空白测试工程")
    if PROJECT_DIR.is_dir():
        log(f"  已存在, 复用: {PROJECT_DIR}")
        return

    log(f"  未发现 {PROJECT_DIR}, 通过 Source API 新建 ...")
    env = run_cli(["open", "--headless", "true"])
    session = must_ok(env, "open(裸编辑器)")["sessionId"]
    log(f"  临时 session: {session}")
    try:
        code = """
const uuid = await eda.dmt_Project.createProject(
  '__PROJECT_NAME__', '__PROJECT_NAME__', undefined, undefined,
  'lceda-pro CLI smoke test sandbox (task #001)', undefined, 'eprj3'
);
if (!uuid) throw new Error('createProject 返回 undefined');
await eda.dmt_Project.waitForReady(uuid, 60000);
return { uuid };
"""
        code = code.replace("__PROJECT_NAME__", PROJECT_NAME)
        value = must_ok(invoke(session, code, "create_project"), "createProject")
        log(f"  已创建工程 UUID: {value['uuid']}")
    finally:
        run_cli(["session", "close", "--session", session, "--destroy"])


def step_open() -> str:
    banner("步骤 3 / open - 打开测试工程并取得 session id")
    env = run_cli(["open", "--path", str(PROJECT_FILE).replace("\\", "/"),
                   "--headless", "true"])
    value = must_ok(env, "open")
    session = value["sessionId"]
    log(f"  session id  : {session}")
    log(f"  renderId    : {value.get('renderId')}")
    log(f"  path        : {value.get('path')}")
    log(f"  headless    : {value.get('headless')}")
    log(f"  打开耗时    : {env.get('durationMs')} ms")
    return session


def step_source_write(session: str) -> dict:
    banner("步骤 4 / invoke - 最小 Source API 操作 + 双等待屏障")
    net_name = f"{NET_PREFIX}_{datetime.now().strftime('%H%M%S')}"

    code = """
const NET = '__NET_NAME__';
const out = { net: NET, steps: [] };

// --- 0. 工程与图页标识 (不猜名字, 全部回读) ---
// 刚 open 的会话里工程树异步加载, getCurrentProjectInfo() 可能短暂返回 undefined。
// 这里用轮询屏障等待就绪, 而不是固定 sleep。
const waitTick = (ms) => new Promise(
  (r) => eda.sys_Timer.setTimeoutTimer('wait-' + Math.random(), ms, r)
);

let cur = null;
let readyTries = 0;
const tReady = Date.now();
while (Date.now() - tReady < 30000) {
  cur = await eda.dmt_Project.getCurrentProjectInfo();
  if (cur && cur.uuid) break;
  readyTries++;
  await waitTick(200);
}
if (!cur || !cur.uuid) throw new Error('PROJECT_NOT_READY: 工程 30s 内未就绪');
const projectId = cur.uuid;
out.projectReady = { tries: readyTries, ms: Date.now() - tReady, name: cur.friendlyName };

let schs = [];
const tSch = Date.now();
while (Date.now() - tSch < 30000) {
  schs = await eda.dmt_Schematic.getAllSchematicsInfo();
  if (schs.length) break;
  await waitTick(200);
}
if (!schs.length) throw new Error('NO_SCHEMATIC: 工程内没有任何原理图');
out.schematicWaitMs = Date.now() - tSch;
const sch = schs.find(s => s.name === 'Schematic2') || schs[schs.length - 1];
const page = sch.page[0];
const identity = { projectId, schematicName: sch.name, pageName: page.name };
out.identity = identity;
out.schematicCount = schs.length;

// --- 1. 读取工程信息 (Source 之外的只读探测) ---
const info = await eda.dmt_Project.getProjectInfo(projectId);
out.projectInfo = info;

// --- 2. 最小 Source 写入: 一条带网络名的导线 ---
const tWrite = Date.now();
const w = await eda.sch_SourcePrimitiveWire.add({
  ...identity,
  line: [[0, 0], [100, 0], [100, 50]],
  net: NET
});
out.write = { ok: w.ok, ms: Date.now() - tWrite };
if (!w.ok) throw new Error('WIRE_ADD_FAILED: ' + JSON.stringify(w.error));
out.write.value = w.value;
const primitiveId = w.value.primitiveId;

// --- 3. 落盘状态快照 ---
const st = await eda.sch_SourceDocument.getPersistState({ projectId });
out.persistStateBefore = st.ok ? st.value : st.error;

// --- 4. 屏障 A: 磁盘落盘 waitForPersistReady ---
const tA = Date.now();
const bA = await eda.sch_SourceDocument.waitForPersistReady({ projectId, timeoutMs: 30000 });
out.barrierPersist = {
  ok: bA.ok,
  wallMs: Date.now() - tA,
  value: bA.ok ? bA.value : bA.error
};
if (!bA.ok) throw new Error('PERSIST_BARRIER_FAILED: ' + JSON.stringify(bA.error));

// --- 5. 打开原理图页, 让画布链路激活 ---
const tabId = await eda.dmt_EditorControl.openDocument(page.uuid);
const docReady = await eda.dmt_EditorControl.waitForDocumentReady(tabId, 60000);
out.openDocument = { tabId, ready: docReady };

// --- 6. 屏障 B: 画布/读模型一致性 waitForAllDocsConsistent ---
const tB = Date.now();
const bB = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
out.barrierConsistent = {
  ok: !!bB.ok,
  timeout: !!bB.timeout,
  wallMs: Date.now() - tB,
  internalMs: (bB.endTime && bB.startTime) ? (bB.endTime - bB.startTime) : null,
  details: bB.details || []
};
if (!bB.ok) throw new Error('CONSISTENCY_BARRIER_FAILED: ' + JSON.stringify(bB));

// --- 7. 屏障之后回读画布, 确认写入对读模型可见 ---
const wires = await eda.sch_PrimitiveWire.getAll(NET);
out.canvasReadback = {
  count: wires.length,
  nets: wires.map(x => x.getState_Net()),
  ids: wires.map(x => x.getState_PrimitiveId())
};

// --- 8. 收尾: 落盘状态复核 ---
const st2 = await eda.sch_SourceDocument.getPersistState({ projectId });
out.persistStateAfter = st2.ok ? st2.value : st2.error;

return out;
"""
    code = code.replace("__NET_NAME__", net_name)
    env = invoke(session, code, "source_smoke")
    log(f"  信封顶层 ok      : {env.get('ok')}")
    log(f"  invoke 耗时      : {env.get('durationMs')} ms")
    value = must_ok(env, "invoke(Source 冒烟)")
    return value


def step_close(session: str) -> None:
    banner("步骤 6 / session close --destroy")
    env = run_cli(["session", "close", "--session", session, "--destroy"])
    log(f"  {json.dumps(env, ensure_ascii=False)}")


# ---------------------------------------------------------------- 报告

def report(doctor: dict, session: str, result: dict) -> None:
    banner("实测结果汇总")
    ident = result["identity"]
    log(f"  工程 UUID        : {ident['projectId']}")
    log(f"  原理图 / 图页    : {ident['schematicName']} / {ident['pageName']}")
    log(f"  写入网络名       : {result['net']}")
    log(f"  导线组 primitiveId: {result['write']['value'].get('primitiveId')}")
    log("")
    log("  --- 异步等待屏障实测 ---")
    bp = result["barrierPersist"]
    log(f"  waitForPersistReady        ok={bp['ok']}  耗时={bp['wallMs']} ms  "
        f"waitedMs={bp['value'].get('waitedMs')}  pendingDocs={bp['value'].get('pendingDocs')}")
    bc = result["barrierConsistent"]
    log(f"  waitForAllDocsConsistent   ok={bc['ok']}  耗时={bc['wallMs']} ms  "
        f"timeout={bc['timeout']}  内部耗时={bc['internalMs']} ms")
    log("")
    log(f"  画布回读导线数    : {result['canvasReadback']['count']}")
    log(f"  画布回读网络名    : {result['canvasReadback']['nets']}")
    log(f"  落盘前状态        : {json.dumps(result['persistStateBefore'], ensure_ascii=False)}")
    log(f"  落盘后状态        : {json.dumps(result['persistStateAfter'], ensure_ascii=False)}")

    checks = [
        ("doctor connected == true", doctor.get("connected") is True),
        ("bridgeVersion 与 CLI 版本匹配", doctor.get("versionMatch") is True),
        ("Source 写入返回 ok", result["write"]["ok"] is True),
        ("waitForPersistReady 无报错", result["barrierPersist"]["ok"] is True),
        ("waitForAllDocsConsistent 无报错",
         result["barrierConsistent"]["ok"] is True
         and result["barrierConsistent"]["timeout"] is False),
        ("画布回读到本次写入的网络", result["canvasReadback"]["count"] >= 1),
        ("落盘后无待落盘文档",
         not result["persistStateAfter"].get("pendingDocs")
         and result["persistStateAfter"].get("pendingManifest") is False),
    ]
    log("")
    log("  --- 断言 ---")
    for label, passed in checks:
        log(f"  [{'PASS' if passed else 'FAIL'}] {label}")
    failed = [l for l, p in checks if not p]
    log("")
    if failed:
        raise RuntimeError(f"{len(failed)} 项断言未通过: {failed}")
    log(f"  全部 {len(checks)} 项断言通过。")


# ---------------------------------------------------------------- 主流程

def main() -> int:
    parser = argparse.ArgumentParser(description="lceda-pro CLI 冒烟测试")
    parser.add_argument("--keep-session", action="store_true",
                        help="测试结束后不关闭会话, 便于人工观察")
    args = parser.parse_args()

    started = time.time()
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    banner("嘉立创EDA专业版 CLI 冒烟测试 (任务书 #001)")
    log(f"  时间        : {datetime.now().isoformat(timespec='seconds')}")
    log(f"  CLI         : {CLI}")
    log(f"  工作区      : {WORKSPACE}")
    log(f"  工程根      : {PROJECTS_ROOT}")
    log(f"  测试工程    : {PROJECT_FILE}")
    log(f"  Python      : {sys.version.split()[0]}")

    if not CLI.exists():
        log(f"[FAIL] 未找到 CLI: {CLI}")
        return 2

    session = None
    try:
        doctor = step_doctor()
        step_ensure_project()
        session = step_open()
        result = step_source_write(session)
        report(doctor, session, result)

        banner("测试结论")
        log("  全部通过 - CLI 控制编辑器与 Source API 异步等待屏障均可用。")
        return_code = 0
    except Exception as exc:  # noqa: BLE001
        banner("测试结论")
        log(f"  [FAIL] {type(exc).__name__}: {exc}")
        return_code = 1
    finally:
        if session and not args.keep_session:
            try:
                step_close(session)
            except Exception as exc:  # noqa: BLE001
                log(f"  [WARN] 关闭会话失败: {exc}")
        elif session:
            log(f"\n  会话保留中: {session}")
            log(f"  手动关闭: \"{CLI}\" session close --session {session} --destroy")

        elapsed = time.time() - started
        banner("总耗时")
        log(f"  {elapsed:.2f} s")

        log_path = LOG_DIR / "smoke_test.log"
        log_path.write_text("\n".join(_LOG_LINES) + "\n", encoding="utf-8")
        print(f"\n日志已写入: {log_path}", flush=True)

    return return_code


if __name__ == "__main__":
    sys.exit(main())
