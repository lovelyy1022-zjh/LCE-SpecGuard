#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
嘉立创EDA专业版 CLI —— Agent 闭环能力探测器
任务书 #002 / scripts/probe_agent_loop.py

目标
    在 tests/sandbox_demo 工程上，实测并记录「读取工程状态 -> AI 决策修改 -> 触发 DRC/ERC 复验」
    这一完整闭环所需的全部 CLI / 编辑器 API，并把每一次调用封装成**标准 Python 工具函数**，
    同时导出**标准 MCP Tool 定义**，使不同大模型厂商可以用同一套用例跑同一套工具。

三条红线（脚本内逐条落地，不是口号）
    1. 不碰磁盘：全程只用 lceda-pro invoke 调编辑器 API，从不读写 .eprj3 / .esch2 / .epcb2。
    2. 不用固定 sleep 当屏障：每次 Source 写入后依次调用
       SCH_SourceDocument.waitForPersistReady（落盘）与
       SCH_Document.waitForAllDocsConsistent（拓扑 / DRC 刷新）后才读取验证。
       工程刚 open 完也是**轮询** getReadyState + 文档列表，而不是睡固定秒数。
    3. 引脚坐标只信 SCH_SourcePin.getGeometry()，不自行推算。

用法
    python scripts/probe_agent_loop.py                     # 默认探测 tests/sandbox_demo
    python scripts/probe_agent_loop.py --keep-session      # 保留无头会话便于人工复查
    python scripts/probe_agent_loop.py --emit-mcp-schema   # 只导出 MCP 工具定义
    python scripts/probe_agent_loop.py --project "555呼吸灯板"

产物
    logs/agent_loop/<时间戳>/report.json   结构化实测报告
    logs/agent_loop/<时间戳>/run.log       控制台全文
    tmp/agent_loop/*.js                    每次 invoke 实际执行的 JS 源码（可审计）
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

# --------------------------------------------------------------------- 常量

CLI = Path(r"D:\lceda-pro\lceda-pro.exe")
WORKSPACE = Path(__file__).resolve().parent.parent
TMP = WORKSPACE / "tmp" / "agent_loop"
LOG_ROOT = WORKSPACE / "logs" / "agent_loop"
PROJECTS_ROOT = Path(os.path.expanduser(r"~\Documents\LCEDA-Pro\projects"))
DEFAULT_PROJECT = "sandbox_demo"

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass

_LOG: list[str] = []


def log(msg: str = "") -> None:
    print(msg, flush=True)
    _LOG.append(msg)


def banner(title: str) -> None:
    log("")
    log("=" * 78)
    log(f"  {title}")
    log("=" * 78)


# --------------------------------------------------------------- CLI 封装层

class CliError(RuntimeError):
    """CLI 信封 ok:false 或 invoke 内部业务失败。"""


class LcedaCli:
    """lceda-pro 命令行的最小封装：只负责发命令、解析 JSON 信封、管理会话。"""

    def __init__(self, exe: Path = CLI, tmp: Path = TMP) -> None:
        self.exe = exe
        self.tmp = tmp
        self.tmp.mkdir(parents=True, exist_ok=True)

    # -- 基础 ---------------------------------------------------------
    def run(self, args: list[str], timeout: int = 300) -> dict:
        proc = subprocess.run(
            [str(self.exe), *args], capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
        )
        raw = (proc.stdout or "").strip()
        if not raw:
            raise CliError(
                f"CLI 无输出 (rc={proc.returncode}): {' '.join(args[:3])}\n"
                f"stderr: {(proc.stderr or '').strip()[:400]}"
            )
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise CliError(f"CLI 输出非 JSON: {raw[:400]}") from exc

    def doctor(self) -> dict:
        return self.run(["doctor"])

    def mode(self) -> str:
        return self.run(["mode", "query"]).get("value", {}).get("mode", "UNKNOWN")

    def open(self, project_path: Path, headless: bool = True) -> str:
        env = self.run(
            ["open", "--path", str(project_path).replace("\\", "/"),
             "--headless", "true" if headless else "false"],
            timeout=300,
        )
        if not env.get("ok"):
            raise CliError(f"open 失败: {env.get('error')}")
        return env["value"]["sessionId"]

    def close(self, session: str) -> dict:
        return self.run(["session", "close", "--session", session, "--destroy"], timeout=120)

    # -- invoke -------------------------------------------------------
    def invoke(self, session: str, name: str, code: str,
               args: dict | None = None, timeout_ms: int = 180_000) -> Any:
        """执行一段异步函数体；返回 invoke 信封里的 value。

        注意：invoke 的顶层 ok:true 只代表 JS 跑完了。真正的业务成败由 JS 内部
        显式 throw 决定，因此每个工具函数的 JS 都会在业务失败时抛错。
        """
        code_file = self.tmp / f"{name}.js"
        code_file.write_text(code, encoding="utf-8")
        cmd = [
            "invoke", "--session", session,
            "--code-file", str(code_file).replace("\\", "/"),
            "--ext-uuid", "eda",
            "--timeout", str(timeout_ms),
        ]
        if args is not None:
            cmd += ["--args", json.dumps(args, ensure_ascii=False)]
        env = self.run(cmd, timeout=timeout_ms // 1000 + 120)
        if not env.get("ok"):
            err = env.get("error", {})
            raise CliError(f"{name} 调用失败: {err.get('code')} - {err.get('message')}")
        return env.get("value")


# ------------------------------------------------------- JS 源码（可审计）

JS_PREAMBLE = r"""
const A = __CLI__.args || {};
const t0 = Date.now();
const must = (r, what) => {
  if (!r || r.ok !== true) {
    const e = (r && r.error) || {};
    throw new Error(what + ' 失败: ' + (e.code || '?') + ' - ' + (e.message || '?'));
  }
  return r.value;
};
// 两道等待屏障：落盘 + 画布/拓扑刷新。禁止用固定 sleep 代替。
const barriers = async (projectId) => {
  const p = await eda.sch_SourceDocument.waitForPersistReady({ projectId });
  const c = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
  return {
    persist: p && p.ok ? (p.value || {}) : { ok: false, error: p && p.error },
    consistent: c ? { ok: c.ok, timeout: c.timeout, startTime: c.startTime, endTime: c.endTime } : null,
  };
};
const openDoc = async (uuid) => {
  let tab = await eda.dmt_EditorControl.openDocument(uuid);
  if (!tab) {
    // 同一会话里重复 open 偶发返回 undefined，稍后重试一次（这是重试，不是等待屏障）
    await new Promise(r => setTimeout(r, 300));
    tab = await eda.dmt_EditorControl.openDocument(uuid);
  }
  if (!tab) throw new Error('openDocument 返回 undefined: ' + uuid);
  await eda.dmt_EditorControl.waitForDocumentReady(tab, 60000);
  const c = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
  return { tab, consistent: c && c.ok };
};
"""

JS_BOOT = JS_PREAMBLE + r"""
// 工程 open 之后不能立刻读：轮询 getReadyState + 文档列表，两者都满足才继续。
// 这里的 sleep 只是**轮询间隔**，不是等待屏障本身——退出条件由 readyState 与文档列表决定。
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const deadline = Date.now() + 90000;
const timeline = [];
let project = null, pcbs = [], boards = [], schematics = [];
while (Date.now() < deadline) {
  let rs = 'unknown';
  try { rs = await eda.dmt_Project.getReadyState(); } catch (e) { rs = 'THROW:' + e.message; }
  try { project = await eda.dmt_Project.getCurrentProjectInfo(); } catch (e) { project = null; }
  try { pcbs = (await eda.dmt_Pcb.getAllPcbsInfo()) || []; } catch (e) { pcbs = []; }
  try { boards = (await eda.dmt_Board.getAllBoardsInfo()) || []; } catch (e) { boards = []; }
  try { schematics = (await eda.dmt_Schematic.getAllSchematicsInfo()) || []; } catch (e) { schematics = []; }
  timeline.push({ ms: Date.now() - t0, readyState: rs, hasProject: !!project, pcbs: pcbs.length, schematics: schematics.length });
  if (project && pcbs.length > 0 && schematics.length > 0) break;
  // 必须让出宏任务队列，否则工程加载任务会被饿死，getCurrentProjectInfo 永远 undefined
  await sleep(400);
}
if (!project) throw new Error('工程未就绪：getCurrentProjectInfo 始终为 undefined；时间线=' + JSON.stringify(timeline));
return {
  editorVersion: eda.sys_Environment.getEditorCurrentVersion(),
  isClient: eda.sys_Environment.isClient(),
  halfOffline: eda.sys_Environment.isHalfOfflineMode(),
  project: { uuid: project.uuid, name: project.name },
  pcbs: pcbs.map(x => ({ uuid: x.uuid, name: x.name })),
  schematics: schematics.map(s => ({
    uuid: s.uuid, name: s.name,
    pages: (s.page || []).map(p => ({ uuid: p.uuid, name: p.name })),
  })),
  bootTimeline: timeline,
  bootMs: Date.now() - t0,
};
"""

JS_PRUNE = JS_PREAMBLE + r"""
// 预清理：删除上一次探测可能残留的图元，保证每次运行都是干净基线。
// 两条判据，都不碰工程原有内容：
//   (a) 上一轮状态文件里记录的**精确图元 ID**（最可靠，PCB 器件位号是自动分配的，靠前缀匹配不住）
//   (b) 带探测前缀的位号 / 网络名（兜底，覆盖状态文件丢失的情况）
const out = { schematic: {}, pcb: {}, byStateFile: [] };
const prefix = A.prefix;
// 状态文件是一个「待清理 ID 队列」的数组，多轮异常中断留下的残留可以一起清掉
const raw = Array.isArray(A.prevIds) ? A.prevIds : [];
const prev = {
  schComponents: [...new Set(raw.flatMap(e => e.schComponents || []))],
  schWires: [...new Set(raw.flatMap(e => e.schWires || []))],
  schNetLabels: [...new Set(raw.flatMap(e => e.schNetLabels || []))],
  pcbComponents: [...new Set(raw.flatMap(e => e.pcbComponents || []))],
  pcbTracks: [...new Set(raw.flatMap(e => e.pcbTracks || []))],
};

const swallow = async (fn, id) => {
  const r = await fn(id);
  out.byStateFile.push({ id, ok: !!(r && r.ok), error: r && r.error ? r.error.code : null });
  return r;
};

// --- 原理图侧 ---
await openDoc(A.pageUuid);
for (const id of prev.schNetLabels) {
  await swallow((x) => eda.sch_SourcePrimitiveAttribute.removeNetLabel({
    projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName, primitiveId: x }), id);
}
for (const id of prev.schWires) {
  await swallow((x) => eda.sch_SourcePrimitiveWire.remove({
    projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName, primitiveId: x }), id);
}
for (const id of prev.schComponents) {
  await swallow((x) => eda.sch_SourcePrimitiveComponent.remove({
    projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName,
    primitiveId: x, withWires: true }), id);
}
const parts = (await eda.sch_PrimitiveComponent.getAll('part')) || [];
const staleParts = parts.filter(p => String(p.designator || '').startsWith(prefix));
for (const p of staleParts) {
  must(await eda.sch_SourcePrimitiveComponent.remove({
    projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName,
    primitiveId: p.primitiveId, withWires: true,
  }), 'remove stale component');
}
const wires = (await eda.sch_PrimitiveWire.getAll()) || [];
const staleWires = wires.filter(w => String(w.net || '').startsWith('AGENT_'));
for (const w of staleWires) {
  must(await eda.sch_SourcePrimitiveWire.remove({
    projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName,
    primitiveId: w.primitiveId,
  }), 'remove stale wire');
}
const attrs = (await eda.sch_PrimitiveAttribute.getAll()) || [];
const staleLabels = attrs.filter(a => (a.key === 'Net' || a.key === 'NET') && String(a.value || '').startsWith('AGENT_'));
for (const a of staleLabels) {
  must(await eda.sch_SourcePrimitiveAttribute.removeNetLabel({
    projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName,
    primitiveId: a.primitiveId,
  }), 'remove stale net label');
}
const flags = (await eda.sch_PrimitiveComponent.getAll('netflag')) || [];
const staleFlags = flags.filter(f => String(f.name || '').startsWith('AGENT_'));
for (const f of staleFlags) {
  must(await eda.sch_SourcePrimitiveComponent.removeNetFlag({
    projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName,
    primitiveId: f.primitiveId,
  }), 'remove stale net flag');
}
out.schematic = {
  components: staleParts.map(p => p.designator),
  wires: staleWires.length, netLabels: staleLabels.length, netFlags: staleFlags.length,
};

// --- PCB 侧 ---
await openDoc(A.pcbUuid);
for (const id of prev.pcbTracks) {
  await swallow((x) => eda.pcb_PrimitiveLine.delete(x), id);
}
for (const id of prev.pcbComponents) {
  await swallow((x) => eda.pcb_PrimitiveComponent.delete(x), id);
}
const tracks = (await eda.pcb_PrimitiveLine.getAll()) || [];
const staleTracks = tracks.filter(l => String(l.net || '').startsWith('AGENT_'));
if (staleTracks.length) await eda.pcb_PrimitiveLine.delete(staleTracks.map(l => l.primitiveId));
const pcbComps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
const staleComps = pcbComps.filter(c => String(c.designator || '').startsWith(prefix));
for (const c of staleComps) await eda.pcb_PrimitiveComponent.delete(c.primitiveId);
out.pcb = { tracks: staleTracks.length, components: staleComps.map(c => c.designator) };
out.barriers = await barriers(A.projectId);
return out;
"""

JS_SCH_READ = JS_PREAMBLE + r"""
// 原理图读取：器件 / 属性 / 引脚几何 / 导线 / 网表
await openDoc(A.pageUuid);
const identity = { projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName };
const parts = (await eda.sch_PrimitiveComponent.getAll('part')) || [];
const flags = (await eda.sch_PrimitiveComponent.getAll('netflag')) || [];
const wires = (await eda.sch_PrimitiveWire.getAll()) || [];
const attrs = (await eda.sch_PrimitiveAttribute.getAll()) || [];

const components = [];
for (const p of parts) {
  // 引脚绝对坐标只信 getGeometry，绝不自行推算
  let pins = [];
  try {
    const g = await eda.sch_SourcePin.getGeometry({ ...identity, primitiveId: p.primitiveId });
    pins = (g && g.ok ? g.value : []).map(x => ({
      pinId: x.pinId, pinNumber: x.pinNumber, pinName: x.pinName,
      x: x.x, y: x.y, side: x.side, length: x.length,
      direction: x.direction, bodyBBox: x.bodyBBox,
    }));
  } catch (e) { pins = [{ error: e.message }]; }
  const prop = p.otherProperty || {};
  components.push({
    primitiveId: p.primitiveId,
    designator: p.designator,
    x: p.x, y: p.y, rotation: p.rotation, mirror: p.mirror,
    componentName: (p.component || {}).name,
    symbolName: (p.symbol || {}).name,
    footprint: p.footprint ? p.footprint.name : (prop.Footprint || null),
    value: prop.Value || null,
    lcsc: prop['Supplier Part'] || null,
    manufacturerPart: prop['Manufacturer Part'] || null,
    supplierFootprint: prop['Supplier Footprint'] || null,
    uniqueId: p.uniqueId || null,
    pinCount: pins.length,
    pins,
  });
}

const netLabelAttrs = attrs.filter(a => a.key === 'Net' || a.key === 'NET' || a.key === 'Net Label');

// 网表：连接关系在 components[].pinInfoMap，没有顶层 nets 字段
const rawNetlist = await eda.sch_Netlist.getNetlist();
let netlist = null;
try {
  const parsed = JSON.parse(rawNetlist);
  const nets = {};
  const rows = [];
  for (const [uid, c] of Object.entries(parsed.components || {})) {
    const designator = c.designator || (c.props || {}).Designator || null;
    const value = (c.props || {}).Value || null;
    const footprint = (c.props || {}).Footprint || null;
    for (const [pinNumber, pin] of Object.entries(c.pinInfoMap || {})) {
      rows.push({ uniqueId: uid, designator, value, footprint, pinNumber, pinName: pin.name, net: pin.net });
      if (pin.net) (nets[pin.net] = nets[pin.net] || []).push({ designator, pinNumber, pinName: pin.name });
    }
  }
  netlist = {
    version: parsed.version,
    componentCount: Object.keys(parsed.components || {}).length,
    pinRowCount: rows.length,
    netCount: Object.keys(nets).length,
    nets,
    rows,
    topLevelKeys: Object.keys(parsed),
  };
} catch (e) {
  netlist = { error: 'JSON.parse 失败: ' + e.message, head: String(rawNetlist).slice(0, 200) };
}

return {
  identity,
  open: { tab: A.pageUuid },
  counts: { components: components.length, netFlags: flags.length, wires: wires.length, attributes: attrs.length },
  components,
  netFlags: flags.map(f => ({ primitiveId: f.primitiveId, name: f.name, x: f.x, y: f.y, rotation: f.rotation })),
  wires: wires.map(w => ({ primitiveId: w.primitiveId, net: w.net, line: w.line })),
  netLabels: netLabelAttrs.map(a => ({ primitiveId: a.primitiveId, key: a.key, value: a.value, x: a.x, y: a.y })),
  netlist,
  barriers: await barriers(A.projectId),
};
"""

JS_PCB_READ = JS_PREAMBLE + r"""
// PCB 读取：器件 / 焊盘 / 走线 / 过孔 / 板框 / 网表
await openDoc(A.pcbUuid);
const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
const pads = (await eda.pcb_PrimitivePad.getAll()) || [];
const lines = (await eda.pcb_PrimitiveLine.getAll()) || [];
const arcs = (await eda.pcb_PrimitiveArc.getAll()) || [];
const vias = (await eda.pcb_PrimitiveVia.getAll()) || [];
const nets = (await eda.pcb_Net.getAllNets()) || [];

// 板框：层 11 的 Polyline
let outline = null;
try {
  const found = await eda.pcb_Primitive.findPrimitives({ layers: [11], locked: false, limit: 200 });
  if (found && found.items && found.items.length) {
    const bbox = await eda.pcb_Primitive.getPrimitivesBBox(found.items.map(i => i.primitiveId));
    const first = found.items[0];
    let polygon = null;
    try {
      const p = await eda.pcb_PrimitivePolyline.get(first.primitiveId);
      polygon = p ? p.polygon : null;
    } catch (e) { polygon = { error: e.message }; }
    outline = { count: found.items.length, bbox, lineWidth: first.lineWidth, polygon };
  }
} catch (e) { outline = { error: e.message }; }

const padShape = (p) => Array.isArray(p) ? p[0] : (p && p.type) || null;

return {
  counts: {
    components: comps.length, pads: pads.length, lines: lines.length,
    arcs: arcs.length, vias: vias.length, nets: nets.length,
  },
  components: comps.map(c => ({
    primitiveId: c.primitiveId, designator: c.designator,
    footprint: c.footprint ? c.footprint.name : null,
    layer: c.layer, x: c.x, y: c.y, rotation: c.rotation,
    padCount: (c.pads || []).length,
  })),
  pads: pads.map(p => ({
    primitiveId: p.primitiveId, padNumber: p.padNumber, net: p.net, layer: p.layer,
    x: p.x, y: p.y, rotation: p.rotation, shape: padShape(p.pad), hole: p.hole,
  })),
  lines: lines.map(l => ({
    primitiveId: l.primitiveId, net: l.net, layer: l.layer,
    startX: l.startX, startY: l.startY, endX: l.endX, endY: l.endY, lineWidth: l.lineWidth,
  })),
  vias: vias.map(v => ({
    primitiveId: v.primitiveId, net: v.net, x: v.x, y: v.y,
    diameter: v.diameter, holeDiameter: v.holeDiameter, viaType: v.viaType,
  })),
  outline,
  netNames: nets.map(n => n.net || n.name),
  barriers: await barriers(A.projectId),
};
"""

JS_SCH_UPDATE_COMPONENT = JS_PREAMBLE + r"""
// 修改器件属性 / 参数（阻值、容值等）
const identity = { projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName };
const before = must(await eda.sch_SourcePrimitiveComponent.get({ ...identity, primitiveId: A.primitiveId }), 'get');
const res = must(await eda.sch_SourcePrimitiveComponent.update({
  ...identity, primitiveId: A.primitiveId, properties: A.properties,
}), 'update');
const after = must(await eda.sch_SourcePrimitiveComponent.get({ ...identity, primitiveId: A.primitiveId }), 'get(after)');
return {
  primitiveId: res.primitiveId, designator: res.designator,
  before: before.properties, after: after.properties,
  barriers: await barriers(A.projectId),
};
"""

JS_SCH_MOVE_COMPONENT = JS_PREAMBLE + r"""
// 移动 / 旋转器件（Source 层，无需打开图页）
const identity = { projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName };
const res = must(await eda.sch_SourcePrimitiveComponent.update({
  ...identity, primitiveId: A.primitiveId, x: A.x, y: A.y, rotation: A.rotation,
}), 'update(move)');
const after = must(await eda.sch_SourcePrimitiveComponent.get({ ...identity, primitiveId: A.primitiveId }), 'get');
const geom = must(await eda.sch_SourcePin.getGeometry({ ...identity, primitiveId: A.primitiveId }), 'getGeometry');
return {
  primitiveId: res.primitiveId, designator: res.designator,
  after: { x: after.x, y: after.y, rotation: after.rotation },
  pins: (geom || []).map(g => ({ pinNumber: g.pinNumber, x: g.x, y: g.y, side: g.side })),
  barriers: await barriers(A.projectId),
};
"""

JS_SCH_ADD_COMPONENT = JS_PREAMBLE + r"""
// 放置器件：系统库搜索 -> Source 放置 -> getGeometry 取真实引脚坐标
const identity = { projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName };
const found = await eda.lib_Device.search(A.keyword, undefined, undefined, undefined, A.itemsOfPage || 5, 1);
if (!Array.isArray(found) || !found.length) throw new Error('库搜索无结果: ' + A.keyword);
const dev = found[0];
const res = must(await eda.sch_SourcePrimitiveComponent.add({
  ...identity, libraryUuid: dev.libraryUuid, name: dev.name,
  x: A.x, y: A.y, designator: A.designator, properties: A.properties || undefined,
}), 'add');
const geom = must(await eda.sch_SourcePin.getGeometry({ ...identity, primitiveId: res.primitiveId }), 'getGeometry');
return {
  library: { name: dev.name, libraryUuid: dev.libraryUuid, footprint: dev.footprint, supplierId: dev.supplierId },
  primitiveId: res.primitiveId, designator: res.designator,
  pins: (geom || []).map(g => ({ pinId: g.pinId, pinNumber: g.pinNumber, pinName: g.pinName, x: g.x, y: g.y, side: g.side })),
  barriers: await barriers(A.projectId),
};
"""

JS_SCH_ADD_WIRE = JS_PREAMBLE + r"""
// 新增导线：端点必须精确落在引脚连接点上才会连通（接口不吸附）
const identity = { projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName };
const res = must(await eda.sch_SourcePrimitiveWire.add({ ...identity, line: A.line, net: A.net }), 'addWire');
return { primitiveId: res.primitiveId, net: res.net, line: A.line, barriers: await barriers(A.projectId) };
"""

JS_SCH_ADD_NET_LABEL = JS_PREAMBLE + r"""
// 新增网络标签（Net Label）
const identity = { projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName };
const res = must(await eda.sch_SourcePrimitiveAttribute.addNetLabel({
  ...identity, net: A.net, x: A.x, y: A.y, rotation: A.rotation || 0,
}), 'addNetLabel');
return { primitiveId: res.primitiveId, net: res.net, barriers: await barriers(A.projectId) };
"""

JS_SCH_ADD_NET_FLAG = JS_PREAMBLE + r"""
// 新增网络符号（Net Flag）：字段名是 type 而不是 netFlagType
const identity = { projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName };
const res = must(await eda.sch_SourcePrimitiveComponent.addNetFlag({
  ...identity, type: A.type, net: A.net, x: A.x, y: A.y, rotation: A.rotation || 0,
}), 'addNetFlag');
return { primitiveId: res.primitiveId, type: A.type, net: A.net, barriers: await barriers(A.projectId) };
"""

JS_SCH_REMOVE = JS_PREAMBLE + r"""
// 删除原理图元素（器件 / 导线 / 网络标签 / 网络符号）
// 顺序很重要：先删标签/符号/导线，最后删器件。器件 withWires=true 会连带删掉导线，
// 之后再去删那些导线/标签就会撞 PRIMITIVE_NOT_FOUND。重复删除按幂等处理。
const identity = { projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName };
const out = { skipped: [] };
const isGone = (r) => r && r.ok === false && r.error && r.error.code === 'PRIMITIVE_NOT_FOUND';
const del = async (fn, id, what) => {
  const r = await fn({ ...identity, primitiveId: id });
  if (isGone(r)) { out.skipped.push({ what, id }); return null; }
  return must(r, what);
};
if (A.netLabelIds && A.netLabelIds.length) {
  out.netLabels = [];
  for (const id of A.netLabelIds) out.netLabels.push(await del(eda.sch_SourcePrimitiveAttribute.removeNetLabel, id, 'removeNetLabel'));
}
if (A.netFlagIds && A.netFlagIds.length) {
  out.netFlags = [];
  for (const id of A.netFlagIds) out.netFlags.push(await del(eda.sch_SourcePrimitiveComponent.removeNetFlag, id, 'removeNetFlag'));
}
if (A.wireIds && A.wireIds.length) {
  out.wires = [];
  for (const id of A.wireIds) out.wires.push(await del(eda.sch_SourcePrimitiveWire.remove, id, 'removeWire'));
}
if (A.componentId) {
  const r = await eda.sch_SourcePrimitiveComponent.remove({
    ...identity, primitiveId: A.componentId, withWires: A.withWires !== false,
  });
  if (isGone(r)) out.skipped.push({ what: 'removeComponent', id: A.componentId });
  else out.component = must(r, 'removeComponent');
}
out.barriers = await barriers(A.projectId);
return out;
"""

JS_ERC = JS_PREAMBLE + r"""
// 原理图 ERC：布尔门禁 + 结构化明细
await openDoc(A.pageUuid);
const detail = await eda.sch_Drc.check(true, false, true);
const gate = await eda.sch_Drc.check(true, false, false);
const items = Array.isArray(detail) ? detail : [];
const byType = {}, byRule = {};
for (const it of items) {
  byType[it.type] = (byType[it.type] || 0) + 1;
  byRule[it.rule] = (byRule[it.rule] || 0) + 1;
}
return {
  gatePassed: gate,
  isArray: Array.isArray(detail),
  totalCount: items.length,
  byType, byRule,
  violations: items.map(it => ({
    type: it.type, rule: it.rule,
    primitives: (it.primitives || []).map(p => ({
      primitiveId: p.primitiveId, sheet: p.sheet,
      designator: p.designator || null, name: p.name || null,
    })),
  })),
};
"""

JS_DRC = JS_PREAMBLE + r"""
// PCB DRC：布尔门禁 + 结构化明细（含分组）
await openDoc(A.pcbUuid);
let gate = null;
try { gate = await eda.pcb_Drc.check(true, false, false); } catch (e) { gate = 'ERR:' + e.message; }
let detailed = null;
try {
  const d = await eda.pcb_Drc.checkDetailed({ includeGroups: true });
  detailed = {
    state: d.state, totalCount: d.totalCount, failedItems: d.failedItems,
    checkedAt: d.checkedAt,
    groups: (d.groups || []).map(g => ({ name: g.name, count: g.count })),
    violations: (d.violations || []).map(v => ({
      ruleName: v.ruleName, errorType: v.errorType, layerIds: v.layerIds,
      position: v.position, obj1: v.obj1, obj1Type: v.obj1Type,
      obj2: v.obj2, obj2Type: v.obj2Type, explanation: v.explanation,
    })),
  };
} catch (e) { detailed = { error: e.message }; }
return { gatePassed: gate, detailed };
"""

JS_PCB_ADD_COMPONENT = JS_PREAMBLE + r"""
// 在空 PCB 上从系统库放置器件（沙箱板 PCB 初始为空，这一步本身也是 Act 能力实测）
await openDoc(A.pcbUuid);
const found = await eda.lib_Device.search(A.keyword, undefined, undefined, undefined, 5, 1);
if (!Array.isArray(found) || !found.length) throw new Error('库搜索无结果: ' + A.keyword);
const dev = found[0];
let comp = await eda.pcb_PrimitiveComponent.create(dev, A.layer, A.x, A.y, A.rotation || 0);
if (!comp) throw new Error('pcb_PrimitiveComponent.create 返回空');
// 位号是自动分配的（R1/R2/R3...），必须显式改成探测位号，否则回滚时前缀匹配不住
if (A.designator && comp.designator !== A.designator) {
  comp = (await eda.pcb_PrimitiveComponent.modify(comp.primitiveId, { designator: A.designator })) || comp;
}
const pads = await eda.pcb_PrimitivePad.getAll();
const mine = pads.filter(p => String(p.primitiveId).startsWith(comp.primitiveId));
return {
  library: { name: dev.name, footprint: dev.footprint, supplierId: dev.supplierId },
  primitiveId: comp.primitiveId, designator: comp.designator,
  footprint: comp.footprint ? comp.footprint.name : null,
  layer: comp.layer, x: comp.x, y: comp.y, rotation: comp.rotation,
  pads: mine.map(p => ({ primitiveId: p.primitiveId, padNumber: p.padNumber, net: p.net, x: p.x, y: p.y, layer: p.layer })),
  barriers: await barriers(A.projectId),
};
"""

JS_PCB_DELETE_COMPONENT = JS_PREAMBLE + r"""
// 删除 PCB 器件（回滚用）
await openDoc(A.pcbUuid);
await eda.pcb_PrimitiveComponent.delete(A.primitiveId);
return { deleted: A.primitiveId, barriers: await barriers(A.projectId) };
"""

JS_PCB_MOVE_COMPONENT = JS_PREAMBLE + r"""
// 移动 / 旋转 PCB 器件（画布 API，beta）
await openDoc(A.pcbUuid);
const before = await eda.pcb_PrimitiveComponent.get(A.primitiveId);
const prop = { x: A.x, y: A.y };
if (A.rotation !== undefined && A.rotation !== null) prop.rotation = A.rotation;
const res = await eda.pcb_PrimitiveComponent.modify(A.primitiveId, prop);
const after = await eda.pcb_PrimitiveComponent.get(A.primitiveId);
return {
  designator: after && after.designator,
  before: { x: before && before.x, y: before && before.y, rotation: before && before.rotation },
  after: { x: after && after.x, y: after && after.y, rotation: after && after.rotation },
  returned: res ? { x: res.x, y: res.y } : null,
  barriers: await barriers(A.projectId),
};
"""

JS_PCB_MOVE_SILK = JS_PREAMBLE + r"""
// 移动丝印（位号 Attribute 图元）
await openDoc(A.pcbUuid);
const attrs = (await eda.pcb_PrimitiveAttribute.getAll()) || [];
const target = attrs.find(a => a.primitiveId === A.attributeId);
if (!target) throw new Error('找不到丝印图元: ' + A.attributeId);
const res = await eda.pcb_PrimitiveAttribute.modify(A.attributeId, { x: A.x, y: A.y });
const after = await eda.pcb_PrimitiveAttribute.get(A.attributeId);
return {
  key: after && after.key, value: after && after.value,
  before: { x: target.x, y: target.y },
  after: { x: after && after.x, y: after && after.y },
  returned: res ? { x: res.x, y: res.y } : null,
  barriers: await barriers(A.projectId),
};
"""

JS_PCB_CREATE_TRACK = JS_PREAMBLE + r"""
// 新建走线：必须用位置参数（对象参数会被判为「坐标必须是有限数值」）
await openDoc(A.pcbUuid);
const line = await eda.pcb_PrimitiveLine.create(
  A.net, A.layer, A.startX, A.startY, A.endX, A.endY, A.lineWidth
);
return {
  primitiveId: line && line.primitiveId,
  net: line && line.net, layer: line && line.layer,
  start: [line && line.startX, line && line.startY],
  end: [line && line.endX, line && line.endY],
  lineWidth: line && line.lineWidth,
  barriers: await barriers(A.projectId),
};
"""

JS_PCB_MODIFY_TRACK = JS_PREAMBLE + r"""
// 修改走线属性（线宽 / 端点 / 网络 / 层）
await openDoc(A.pcbUuid);
const before = await eda.pcb_PrimitiveLine.get(A.primitiveId);
const res = await eda.pcb_PrimitiveLine.modify(A.primitiveId, A.property);
const after = await eda.pcb_PrimitiveLine.get(A.primitiveId);
return {
  before: before ? { lineWidth: before.lineWidth, net: before.net, layer: before.layer } : null,
  after: after ? { lineWidth: after.lineWidth, net: after.net, layer: after.layer } : null,
  returned: res ? { lineWidth: res.lineWidth } : null,
  barriers: await barriers(A.projectId),
};
"""

JS_PCB_DELETE_TRACKS = JS_PREAMBLE + r"""
// 删除走线：按 ID 或按网络清理
await openDoc(A.pcbUuid);
let ids = A.primitiveIds || [];
if ((!ids || !ids.length) && A.cleanupNet) {
  const all = (await eda.pcb_PrimitiveLine.getAll()) || [];
  ids = all.filter(l => l.net === A.cleanupNet).map(l => l.primitiveId);
}
let removed = 0;
if (ids.length) {
  await eda.pcb_PrimitiveLine.delete(ids);
  removed = ids.length;
}
return { removed, ids, barriers: await barriers(A.projectId) };
"""

JS_REGION_PROBE = JS_PREAMBLE + r"""
// 区域查询：在有图元时验证能否按矩形范围取回图元（Agent 做局部推理的关键能力）
await openDoc(A.pcbUuid);
const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
if (!comps.length) throw new Error('PCB 无器件，无法验证区域查询');
const c = comps[0];
const out = { component: { designator: c.designator, x: c.x, y: c.y } };
const t = async (label, fn) => {
  try {
    const v = await fn();
    out[label] = { ok: true, count: Array.isArray(v) ? v.length : null,
      types: Array.isArray(v) ? [...new Set(v.map(x => x.primitiveType))] : typeof v };
  } catch (e) { out[label] = { ok: false, error: e.message }; }
};
await t('getPrimitivesInRegion(around component)', () =>
  eda.pcb_Document.getPrimitivesInRegion(c.x - 100, c.x + 100, c.y - 100, c.y + 100));
await t('findPrimitives(bbox around component)', () =>
  eda.pcb_Primitive.findPrimitives({
    bbox: { left: c.x - 100, right: c.x + 100, top: c.y + 100, bottom: c.y - 100 },
    locked: false, limit: 100,
  }).then(r => r.items || []));
return out;
"""

JS_PCB_IMPORT_CHANGES = JS_PREAMBLE + r"""
// 原理图 -> PCB 变更导入（force=true 跳过弹窗并等待导入完成）
await openDoc(A.pcbUuid);
const ok = await eda.pcb_Document.importChanges(undefined, true);
return { ok, barriers: await barriers(A.projectId) };
"""

JS_LIMIT_PROBES = JS_PREAMBLE + r"""
// 受限 / 未实现 API 的负向验证：把「没试过」变成「证伪」
const out = {};
// verdict: 'available' = 能力可用；'unavailable' = 实测证伪；'missing' = 运行时对象不存在
const probe = async (label, fn, kind) => {
  try {
    const v = await fn();
    if (kind === 'exists') {
      const present = v !== 'undefined' && v !== undefined;
      out[label] = { ok: present, verdict: present ? 'available' : 'missing', sample: String(v) };
      return;
    }
    out[label] = { ok: true, verdict: 'available', sample: JSON.stringify(v).slice(0, 220) };
  } catch (e) {
    out[label] = { ok: false, verdict: 'unavailable', error: e.message };
  }
};
await openDoc(A.pcbUuid);
await probe('pcb_PrimitiveLine.create(objectArg)', () =>
  eda.pcb_PrimitiveLine.create({ net: 'GND', layer: 1, startX: 200, startY: 200, endX: 250, endY: 200 }));
await probe('pcb_PrimitiveLine.create(lineWidth=0)', () =>
  eda.pcb_PrimitiveLine.create('GND', 1, 200, 200, 250, 200, 0));
// 板外坐标不做边界校验：创建后立即删除，避免污染工程
await probe('pcb_PrimitiveLine.create(outOfBoard)', async () => {
  const l = await eda.pcb_PrimitiveLine.create('GND', 1, 3000, 3000, 3200, 3000);
  await eda.pcb_PrimitiveLine.delete(l.primitiveId);
  return { createdOutsideBoard: true, primitiveId: l.primitiveId, deleted: true };
});
await probe('pcb_Document.getPrimitivesInRegion', () =>
  eda.pcb_Document.getPrimitivesInRegion(0, 100, 100, 0));
await probe('pcb_Primitive.findPrimitives(bare)', () =>
  eda.pcb_Primitive.findPrimitives({}));
await probe('pcb_SourceDocument(exists?)', async () => typeof eda.pcb_SourceDocument, 'exists');
await probe('pcb_SourcePrimitivePad(exists?)', async () => typeof eda.pcb_SourcePrimitivePad, 'exists');
await probe('pcb_SourcePrimitiveTrack(exists?)', async () => typeof eda.pcb_SourcePrimitiveTrack, 'exists');
await probe('pcb_SourcePrimitiveVia(exists?)', async () => typeof eda.pcb_SourcePrimitiveVia, 'exists');
await probe('pcb_SourceNet(exists?)', async () => typeof eda.pcb_SourceNet, 'exists');
await probe('pcb_SourceDocument.waitForPersistReady(exists?)', async () => typeof (eda.pcb_SourceDocument && eda.pcb_SourceDocument.waitForPersistReady), 'exists');
await probe('LIB_Footprint.getGeometry(projectUuid)', () =>
  eda.lib_Footprint.getGeometry(A.footprintUuid, A.projectId));

await openDoc(A.pageUuid);
await probe('sch_SourceDrc.check', () => eda.sch_SourceDrc.check({ projectId: A.projectId }));
await probe('sch_SourceNet.getConnections', () => eda.sch_SourceNet.getConnections({ projectId: A.projectId }));
await probe('sch_SourceNetlist.getNetlistInRegion', () => eda.sch_SourceNetlist.getNetlistInRegion({ projectId: A.projectId }));
await probe('sch_Net.getAllNets', () => eda.sch_Net.getAllNets());
await probe('sch_Netlist.getNetlist(EasyEDA)', () => eda.sch_Netlist.getNetlist('EasyEDA'));
await probe('sch_Netlist.getNetlist(Protel2).length', async () => String(await eda.sch_Netlist.getNetlist('Protel2')).length);
await probe('addNetFlag(netFlagType 字段)', () =>
  eda.sch_SourcePrimitiveComponent.addNetFlag({
    projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName,
    netFlagType: 'Power', net: 'VCC', x: 0, y: 0,
  }));
// 保留键被拒绝：先临时放一个器件，测完立刻删除，不留残留
await probe('sch_SourcePrimitiveComponent.update(properties 含 Symbol)', async () => {
  const found = await eda.lib_Device.search('0603WAF5101T5E', undefined, undefined, undefined, 3, 1);
  const dev = found[0];
  const tmp = await eda.sch_SourcePrimitiveComponent.add({
    projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName,
    libraryUuid: dev.libraryUuid, name: dev.name, x: 2000, y: 2000, designator: 'R999',
  });
  try {
    return await eda.sch_SourcePrimitiveComponent.update({
      projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName,
      primitiveId: tmp.value.primitiveId, properties: { Symbol: 'x' },
    });
  } finally {
    await eda.sch_SourcePrimitiveComponent.remove({
      projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName,
      primitiveId: tmp.value.primitiveId, withWires: true,
    });
  }
});
// 区域查询：用确实含有图元的区域再测一次，区分「参数非法」与「区域内无图元」
await openDoc(A.pcbUuid);
await probe('pcb_Document.getPrimitivesInRegion(含图元区域)', async () => {
  const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
  if (!comps.length) return 'PCB 无器件，跳过';
  const c = comps[0];
  return eda.pcb_Document.getPrimitivesInRegion(c.x - 100, c.x + 100, c.y - 100, c.y + 100);
});
await probe('pcb_Document.getPrimitivesInRegion(参数顺序 left,right,top,bottom)', () =>
  eda.pcb_Document.getPrimitivesInRegion(-1000, 1000, 1000, -1000));
return out;
"""

JS_FIND_SILK = JS_PREAMBLE + r"""
// 定位器件位号对应的丝印 Attribute 图元
await openDoc(A.pcbUuid);
const attrs = (await eda.pcb_PrimitiveAttribute.getAll()) || [];
const hits = attrs.filter(a => a.value === A.designator && (a.key === 'Designator' || a.key === 'Reference'));
if (!hits.length) throw new Error('未找到位号丝印: ' + A.designator);
const a = hits[0];
return { primitiveId: a.primitiveId, key: a.key, value: a.value, x: a.x, y: a.y, parentPrimitiveId: a.parentPrimitiveId };
"""


# ------------------------------------------------------- 标准工具函数层
#
# 这一层是给「上层 Agent Skill / Workflow」用的：每个函数 = 一个确定性的、可被任何
# 大模型调用的工具。函数签名与 TOOL_SCHEMAS 里的 MCP 定义一一对应。

@dataclass
class ProbeResult:
    step: str
    ok: bool
    duration_ms: int
    data: Any = None
    error: str | None = None

    def as_dict(self) -> dict:
        d = {"step": self.step, "ok": self.ok, "durationMs": self.duration_ms}
        if self.ok:
            d["data"] = self.data
        else:
            d["error"] = self.error
        return d


@dataclass
class AgentToolkit:
    """把 CLI 调用封装成标准 Python 工具函数（同时导出 MCP Tool 定义）。"""

    session: str
    cli: LcedaCli
    project_id: str = ""
    schematic_name: str = ""
    page_name: str = ""
    page_uuid: str = ""
    pcb_uuid: str = ""
    trace: list[ProbeResult] = field(default_factory=list)

    # -- 内部 ---------------------------------------------------------
    def _call(self, step: str, js: str, args: dict | None = None,
              timeout_ms: int = 180_000) -> Any:
        started = time.time()
        try:
            value = self.cli.invoke(self.session, step, js, args, timeout_ms)
            res = ProbeResult(step, True, int((time.time() - started) * 1000), value)
        except Exception as exc:  # noqa: BLE001 - 探测脚本要记录任何失败
            res = ProbeResult(step, False, int((time.time() - started) * 1000), None, str(exc))
        self.trace.append(res)
        mark = "OK " if res.ok else "ERR"
        log(f"  [{mark}] {step:<42} {res.duration_ms:>6} ms"
            + ("" if res.ok else f"  <- {res.error}"))
        if not res.ok:
            raise CliError(res.error or step)
        return res.data

    def _identity(self) -> dict:
        return {
            "projectId": self.project_id,
            "schematicName": self.schematic_name,
            "pageName": self.page_name,
        }

    # -- 会话 / 状态 ---------------------------------------------------
    def boot(self) -> dict:
        return self._call("01_boot", JS_BOOT)

    def barriers(self) -> dict:
        """显式调用两道等待屏障（落盘 + 拓扑刷新）。"""
        js = JS_PREAMBLE + r"""
return { barriers: await barriers(A.projectId) };
"""
        return self._call("02_barriers", js, {"projectId": self.project_id})

    def prune(self, prefix: str, prev_ids: dict | None = None) -> dict:
        """删除上一次探测的残留图元，保证干净基线。

        两条判据：上一轮状态文件记录的精确图元 ID（主），探测前缀匹配（兜底）。
        """
        return self._call("03_prune", JS_PRUNE, {
            **self._identity(), "pageUuid": self.page_uuid,
            "pcbUuid": self.pcb_uuid, "prefix": prefix, "prevIds": prev_ids or {},
        })

    # -- 读取 ---------------------------------------------------------
    def sch_read(self) -> dict:
        args = {**self._identity(), "pageUuid": self.page_uuid}
        return self._call("10_sch_read", JS_SCH_READ, args, timeout_ms=300_000)

    def pcb_read(self) -> dict:
        args = {"projectId": self.project_id, "pcbUuid": self.pcb_uuid}
        return self._call("11_pcb_read", JS_PCB_READ, args, timeout_ms=300_000)

    # -- 原理图写入 ----------------------------------------------------
    def sch_update_component(self, primitive_id: str, properties: dict) -> dict:
        return self._call("20_sch_update_component", JS_SCH_UPDATE_COMPONENT,
                          {**self._identity(), "primitiveId": primitive_id, "properties": properties})

    def sch_move_component(self, primitive_id: str, x: float, y: float,
                           rotation: float | None = None) -> dict:
        args = {**self._identity(), "primitiveId": primitive_id, "x": x, "y": y}
        if rotation is not None:
            args["rotation"] = rotation
        return self._call("21_sch_move_component", JS_SCH_MOVE_COMPONENT, args)

    def sch_add_component(self, keyword: str, x: float, y: float, designator: str,
                          properties: dict | None = None) -> dict:
        return self._call("22_sch_add_component", JS_SCH_ADD_COMPONENT,
                          {**self._identity(), "keyword": keyword, "x": x, "y": y,
                           "designator": designator, "properties": properties})

    def sch_add_wire(self, line: list, net: str = "") -> dict:
        return self._call("23_sch_add_wire", JS_SCH_ADD_WIRE,
                          {**self._identity(), "line": line, "net": net})

    def sch_add_net_label(self, net: str, x: float, y: float, rotation: float = 0) -> dict:
        return self._call("24_sch_add_net_label", JS_SCH_ADD_NET_LABEL,
                          {**self._identity(), "net": net, "x": x, "y": y, "rotation": rotation})

    def sch_add_net_flag(self, net: str, x: float, y: float,
                         flag_type: str = "Power", rotation: float = 0) -> dict:
        return self._call("25_sch_add_net_flag", JS_SCH_ADD_NET_FLAG,
                          {**self._identity(), "type": flag_type, "net": net,
                           "x": x, "y": y, "rotation": rotation})

    def sch_remove(self, component_id: str | None = None, wire_ids: list | None = None,
                   net_label_ids: list | None = None, net_flag_ids: list | None = None,
                   with_wires: bool = True) -> dict:
        return self._call("26_sch_remove", JS_SCH_REMOVE, {
            **self._identity(), "componentId": component_id, "wireIds": wire_ids or [],
            "netLabelIds": net_label_ids or [], "netFlagIds": net_flag_ids or [],
            "withWires": with_wires,
        })

    # -- PCB 写入 ------------------------------------------------------
    def pcb_add_component(self, keyword: str, layer: int, x: float, y: float,
                          rotation: float = 0, designator: str | None = None) -> dict:
        return self._call("37_pcb_add_component", JS_PCB_ADD_COMPONENT, {
            "projectId": self.project_id, "pcbUuid": self.pcb_uuid,
            "keyword": keyword, "layer": layer, "x": x, "y": y,
            "rotation": rotation, "designator": designator,
        })

    def pcb_delete_component(self, primitive_id: str) -> dict:
        return self._call("38_pcb_delete_component", JS_PCB_DELETE_COMPONENT, {
            "projectId": self.project_id, "pcbUuid": self.pcb_uuid, "primitiveId": primitive_id,
        })

    def pcb_move_component(self, primitive_id: str, x: float, y: float,
                           rotation: float | None = None) -> dict:
        args = {"projectId": self.project_id, "pcbUuid": self.pcb_uuid,
                "primitiveId": primitive_id, "x": x, "y": y}
        if rotation is not None:
            args["rotation"] = rotation
        return self._call("30_pcb_move_component", JS_PCB_MOVE_COMPONENT, args)

    def pcb_move_silk(self, attribute_id: str, x: float, y: float) -> dict:
        return self._call("31_pcb_move_silk", JS_PCB_MOVE_SILK,
                          {"projectId": self.project_id, "pcbUuid": self.pcb_uuid,
                           "attributeId": attribute_id, "x": x, "y": y})

    def pcb_find_silk(self, designator: str) -> dict:
        return self._call("32_pcb_find_silk", JS_FIND_SILK,
                          {"projectId": self.project_id, "pcbUuid": self.pcb_uuid,
                           "designator": designator})

    def pcb_create_track(self, net: str, layer: int, start: tuple, end: tuple,
                         line_width: float = 10) -> dict:
        return self._call("33_pcb_create_track", JS_PCB_CREATE_TRACK, {
            "projectId": self.project_id, "pcbUuid": self.pcb_uuid,
            "net": net, "layer": layer,
            "startX": start[0], "startY": start[1],
            "endX": end[0], "endY": end[1], "lineWidth": line_width,
        })

    def pcb_modify_track(self, primitive_id: str, property: dict) -> dict:
        return self._call("34_pcb_modify_track", JS_PCB_MODIFY_TRACK, {
            "projectId": self.project_id, "pcbUuid": self.pcb_uuid,
            "primitiveId": primitive_id, "property": property,
        })

    def pcb_delete_tracks(self, primitive_ids: list | None = None,
                          cleanup_net: str | None = None) -> dict:
        return self._call("35_pcb_delete_tracks", JS_PCB_DELETE_TRACKS, {
            "projectId": self.project_id, "pcbUuid": self.pcb_uuid,
            "primitiveIds": primitive_ids or [], "cleanupNet": cleanup_net,
        })

    def pcb_region_probe(self) -> dict:
        """区域查询能力实测（必须在该区域确实有图元时调用，否则结论不可信）。"""
        return self._call("39_pcb_region_probe", JS_REGION_PROBE,
                          {"projectId": self.project_id, "pcbUuid": self.pcb_uuid})

    def pcb_import_changes(self) -> dict:
        return self._call("36_pcb_import_changes", JS_PCB_IMPORT_CHANGES,
                          {"projectId": self.project_id, "pcbUuid": self.pcb_uuid})

    # -- 复验 ---------------------------------------------------------
    def erc_check(self) -> dict:
        return self._call("40_erc_check", JS_ERC,
                          {"projectId": self.project_id, "pageUuid": self.page_uuid},
                          timeout_ms=300_000)

    def drc_check(self) -> dict:
        return self._call("41_drc_check", JS_DRC,
                          {"projectId": self.project_id, "pcbUuid": self.pcb_uuid},
                          timeout_ms=300_000)

    # -- 受限 API 负向验证 ---------------------------------------------
    def limit_probes(self, footprint_uuid: str, component_id: str) -> dict:
        return self._call("50_limit_probes", JS_LIMIT_PROBES, {
            **self._identity(), "pageUuid": self.page_uuid, "pcbUuid": self.pcb_uuid,
            "footprintUuid": footprint_uuid, "componentId": component_id,
        }, timeout_ms=300_000)


# ----------------------------------------------------- MCP Tool 定义

TOOL_SCHEMAS: list[dict] = [
    {
        "name": "lceda_sch_read",
        "description": "读取原理图全部器件（位号/器件名/型号/LCSC）、每个器件的引脚真实坐标（SCH_SourcePin.getGeometry）、"
                       "全部导线与网络标签，以及完整网表（components[].pinInfoMap -> net）。"
                       "写操作后调用前会自动经过 waitForPersistReady + waitForAllDocsConsistent。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": {"type": "string", "description": "工程 UUID（dmt_Project.getCurrentProjectInfo().uuid）"},
                "schematicName": {"type": "string", "description": "原理图名称，工程内唯一"},
                "pageName": {"type": "string", "description": "图页名称，其原理图内唯一"},
            },
            "required": ["projectId", "schematicName", "pageName"],
        },
    },
    {
        "name": "lceda_pcb_read",
        "description": "读取 PCB 全部器件（位号/封装/坐标/层/旋转角）、焊盘（编号/网络/坐标/形状/孔）、"
                       "走线、过孔与板框（层 11 的 Polyline 与包围盒），以及网络清单。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": {"type": "string"},
                "pcbUuid": {"type": "string", "description": "PCB 文档 UUID（dmt_Pcb.getAllPcbsInfo()）"},
            },
            "required": ["projectId", "pcbUuid"],
        },
    },
    {
        "name": "lceda_sch_update_component",
        "description": "修改原理图器件参数（如阻值 Value、容值），写入后等待落盘与拓扑刷新，返回修改前后的属性。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": {"type": "string"},
                "schematicName": {"type": "string"},
                "pageName": {"type": "string"},
                "primitiveId": {"type": "string", "description": "器件图元 ID"},
                "properties": {"type": "object", "description": "要写入的属性键值对，如 {\"Value\":\"9.9k\"}"},
            },
            "required": ["projectId", "schematicName", "pageName", "primitiveId", "properties"],
        },
    },
    {
        "name": "lceda_sch_add_wire",
        "description": "新增原理图导线。端点必须与引脚连接点坐标完全一致才会连通（接口不吸附）；仅接受水平/垂直段。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": {"type": "string"},
                "schematicName": {"type": "string"},
                "pageName": {"type": "string"},
                "line": {"type": "array", "description": "折线顶点数组，如 [[580,400],[560,400]]"},
                "net": {"type": "string", "description": "网络名，可空"},
            },
            "required": ["projectId", "schematicName", "pageName", "line"],
        },
    },
    {
        "name": "lceda_sch_add_net_label",
        "description": "在指定坐标放置网络标签（Net Label），用于给导线命名网络。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": {"type": "string"},
                "schematicName": {"type": "string"},
                "pageName": {"type": "string"},
                "net": {"type": "string"},
                "x": {"type": "number"},
                "y": {"type": "number"},
                "rotation": {"type": "number", "default": 0},
            },
            "required": ["projectId", "schematicName", "pageName", "net", "x", "y"],
        },
    },
    {
        "name": "lceda_sch_add_net_flag",
        "description": "放置网络符号（电源/地）。注意字段名是 type，取值为 Power / Ground / AnalogGround / ProtectGround。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": {"type": "string"},
                "schematicName": {"type": "string"},
                "pageName": {"type": "string"},
                "net": {"type": "string"},
                "x": {"type": "number"},
                "y": {"type": "number"},
                "type": {"type": "string", "enum": ["Power", "Ground", "AnalogGround", "ProtectGround"]},
                "rotation": {"type": "number", "default": 0},
            },
            "required": ["projectId", "schematicName", "pageName", "net", "x", "y"],
        },
    },
    {
        "name": "lceda_sch_remove",
        "description": "删除原理图器件 / 导线 / 网络标签 / 网络符号，用于回滚探测写入。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": {"type": "string"},
                "schematicName": {"type": "string"},
                "pageName": {"type": "string"},
                "componentId": {"type": "string"},
                "wireIds": {"type": "array", "items": {"type": "string"}},
                "netLabelIds": {"type": "array", "items": {"type": "string"}},
                "netFlagIds": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["projectId", "schematicName", "pageName"],
        },
    },
    {
        "name": "lceda_pcb_add_component",
        "description": "在 PCB 上从系统库放置器件（画布 API，beta）。位号由编辑器自动分配（R1/R2/...），"
                       "需要固定位号时用 designator 参数在放置后立即改写。返回新器件的全部焊盘真实坐标。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": {"type": "string"},
                "pcbUuid": {"type": "string"},
                "keyword": {"type": "string", "description": "库搜索关键字（器件名或型号，如 0603WAF5101T5E）"},
                "layer": {"type": "number", "description": "1=顶层 2=底层"},
                "x": {"type": "number"},
                "y": {"type": "number"},
                "rotation": {"type": "number", "default": 0},
                "designator": {"type": "string", "description": "可选：放置后改写的位号"},
            },
            "required": ["projectId", "pcbUuid", "keyword", "layer", "x", "y"],
        },
    },
    {
        "name": "lceda_pcb_delete_component",
        "description": "删除 PCB 器件（回滚用）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": {"type": "string"},
                "pcbUuid": {"type": "string"},
                "primitiveId": {"type": "string"},
            },
            "required": ["projectId", "pcbUuid", "primitiveId"],
        },
    },
    {
        "name": "lceda_pcb_move_component",
        "description": "移动/旋转 PCB 器件（画布 API，beta）。焊盘坐标会随之更新，返回移动前后的坐标。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": {"type": "string"},
                "pcbUuid": {"type": "string"},
                "primitiveId": {"type": "string"},
                "x": {"type": "number"},
                "y": {"type": "number"},
                "rotation": {"type": "number"},
            },
            "required": ["projectId", "pcbUuid", "primitiveId", "x", "y"],
        },
    },
    {
        "name": "lceda_pcb_move_silk",
        "description": "移动器件丝印（位号 Attribute 图元）坐标。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": {"type": "string"},
                "pcbUuid": {"type": "string"},
                "attributeId": {"type": "string"},
                "x": {"type": "number"},
                "y": {"type": "number"},
            },
            "required": ["projectId", "pcbUuid", "attributeId", "x", "y"],
        },
    },
    {
        "name": "lceda_pcb_create_track",
        "description": "在 PCB 上创建走线。注意必须使用位置参数（net, layer, startX, startY, endX, endY, lineWidth），"
                       "传对象参数会被判为「坐标必须是有限数值」。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": {"type": "string"},
                "pcbUuid": {"type": "string"},
                "net": {"type": "string"},
                "layer": {"type": "number", "description": "1=顶层 2=底层"},
                "startX": {"type": "number"},
                "startY": {"type": "number"},
                "endX": {"type": "number"},
                "endY": {"type": "number"},
                "lineWidth": {"type": "number", "description": "mil；<=0 会抛 INVALID_PARAM"},
            },
            "required": ["projectId", "pcbUuid", "net", "layer", "startX", "startY", "endX", "endY"],
        },
    },
    {
        "name": "lceda_pcb_modify_track",
        "description": "修改走线属性（lineWidth / net / layer / 端点 / primitiveLock）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": {"type": "string"},
                "pcbUuid": {"type": "string"},
                "primitiveId": {"type": "string"},
                "property": {"type": "object"},
            },
            "required": ["projectId", "pcbUuid", "primitiveId", "property"],
        },
    },
    {
        "name": "lceda_pcb_delete_tracks",
        "description": "删除走线：按图元 ID 列表，或按网络名整网清理（用于回滚探测写入）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": {"type": "string"},
                "pcbUuid": {"type": "string"},
                "primitiveIds": {"type": "array", "items": {"type": "string"}},
                "cleanupNet": {"type": "string"},
            },
            "required": ["projectId", "pcbUuid"],
        },
    },
    {
        "name": "lceda_pcb_import_changes",
        "description": "把原理图变更导入 PCB（force=true，跳过弹窗并等待导入完成），用于消除 Netlist Error。",
        "inputSchema": {
            "type": "object",
            "properties": {"projectId": {"type": "string"}, "pcbUuid": {"type": "string"}},
            "required": ["projectId", "pcbUuid"],
        },
    },
    {
        "name": "lceda_erc_check",
        "description": "触发原理图 ERC：返回布尔门禁 + 结构化违规列表（type=fatalError/error/warn，rule，primitives 含 designator/name）。"
                       "注意 strict=true 时 warning 也会让门禁为 false。",
        "inputSchema": {
            "type": "object",
            "properties": {"projectId": {"type": "string"}, "pageUuid": {"type": "string"}},
            "required": ["projectId", "pageUuid"],
        },
    },
    {
        "name": "lceda_drc_check",
        "description": "触发 PCB DRC：返回布尔门禁 + 结构化明细（分组计数 + 每条违规的规则名/错误类型/坐标/涉及图元）。",
        "inputSchema": {
            "type": "object",
            "properties": {"projectId": {"type": "string"}, "pcbUuid": {"type": "string"}},
            "required": ["projectId", "pcbUuid"],
        },
    },
]


def emit_mcp_schema(path: Path) -> Path:
    """导出标准 MCP Tool 定义，供任意大模型客户端直接挂载。"""
    payload = {
        "schemaVersion": "1.0",
        "generatedBy": "scripts/probe_agent_loop.py",
        "target": {
            "product": "嘉立创EDA专业版 / JLCEDA Pro",
            "cli": str(CLI),
            "transport": "lceda-pro invoke --session <id> --code-file <js>",
        },
        "tools": TOOL_SCHEMAS,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


# ------------------------------------------------------------ 探测主流程

def summarize_sch(sch: dict) -> dict:
    comps = sch.get("components", [])
    netlist = sch.get("netlist") or {}
    return {
        "componentCount": len(comps),
        "designators": [c["designator"] for c in comps][:12],
        "wireCount": sch.get("counts", {}).get("wires"),
        "netFlagCount": sch.get("counts", {}).get("netFlags"),
        "netLabelCount": len(sch.get("netLabels", [])),
        "netlistComponentCount": netlist.get("componentCount"),
        "netlistPinRows": netlist.get("pinRowCount"),
        "netlistNets": netlist.get("netCount"),
        "netlistTopLevelKeys": netlist.get("topLevelKeys"),
        "pinGeometrySample": (comps[0]["pins"][:3] if comps and comps[0].get("pins") else []),
    }


def summarize_pcb(pcb: dict) -> dict:
    return {
        "counts": pcb.get("counts"),
        "componentSample": pcb.get("components", [])[:3],
        "padSample": pcb.get("pads", [])[:3],
        "trackSample": pcb.get("lines", [])[:2],
        "viaSample": pcb.get("vias", [])[:2],
        "outline": pcb.get("outline"),
        "netNames": pcb.get("netNames"),
    }


STATE_FILE = WORKSPACE / "tmp" / "agent_loop" / "last_state.json"


def _load_pending() -> list:
    """读取待清理队列：每次探测开始时先写入，正常回滚后清空。"""
    if not STATE_FILE.exists():
        return []
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else [data]


def _save_pending(entries: list) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")


def _write_pending(created: dict, pcb_created: dict, placed: dict,
                   silk: dict, track: dict) -> list:
    """把本次探测创建的图元 ID 追加进待清理队列，供下一轮预清理精确回滚。"""
    entries = _load_pending()
    entries.append({
        "writtenAt": datetime.now().isoformat(timespec="seconds"),
        "schComponents": [created["component"]["primitiveId"]],
        "schWires": [created["wireLeft"]["primitiveId"], created["wireRight"]["primitiveId"]],
        "schNetLabels": [created["netLabel"]["primitiveId"]],
        "pcbComponents": [placed["primitiveId"]],
        "pcbTracks": [track["primitiveId"]],
        "pcbSilk": [silk["primitiveId"]],
    })
    _save_pending(entries)
    return entries


def run_probe(project: str, keep_session: bool, read_only: bool = False) -> dict:
    report: dict = {"task": "agent_loop_probe", "startedAt": datetime.now().isoformat(timespec="seconds")}
    cli = LcedaCli()

    banner("0. 环境基线")
    doctor = cli.doctor()
    mode = cli.mode()
    log(f"  doctor: {json.dumps(doctor.get('value'), ensure_ascii=False)}")
    log(f"  mode  : {mode}")
    report["environment"] = {"doctor": doctor.get("value"), "mode": mode, "cli": str(CLI)}

    project_path = PROJECTS_ROOT / project / f"{project}.eprj3"
    if not project_path.exists():
        raise SystemExit(f"工程不存在: {project_path}")
    log(f"  工程  : {project_path}")

    session = cli.open(project_path)
    log(f"  会话  : {session}（无头）")
    report["session"] = {"id": session, "project": str(project_path), "headless": True}

    tk = AgentToolkit(session=session, cli=cli)
    try:
        # ---------------- 1. 状态感知：定位文档 ----------------
        banner("1. 全局状态感知：工程 / 文档定位")
        boot = tk.boot()
        log(f"  编辑器 {boot['editorVersion']}  isClient={boot['isClient']}  "
            f"halfOffline={boot['halfOffline']}  bootMs={boot['bootMs']}")
        tk.project_id = boot["project"]["uuid"]
        sch = boot["schematics"][0]
        tk.schematic_name = sch["name"]
        tk.page_name = sch["pages"][0]["name"]
        tk.page_uuid = sch["pages"][0]["uuid"]
        tk.pcb_uuid = boot["pcbs"][0]["uuid"]
        log(f"  工程 {boot['project']['name']} -> 原理图 {tk.schematic_name}/{tk.page_name}，PCB {boot['pcbs'][0]['name']}")
        report["boot"] = boot
        report["identity"] = {
            "projectId": tk.project_id, "schematicName": tk.schematic_name,
            "pageName": tk.page_name, "pageUuid": tk.page_uuid, "pcbUuid": tk.pcb_uuid,
        }

        # ---------------- 1.5 预清理 ----------------
        if read_only:
            banner("1.5 预清理：只读模式跳过（不改动工程）")
            pruned = {"schematic": {"components": [], "wires": 0, "netLabels": 0},
                      "pcb": {"components": [], "tracks": 0}, "skipped": "read-only"}
        else:
            banner("1.5 预清理：删除上一次探测的残留图元（只匹配探测前缀）")
            prev_state = _load_pending()
            pruned = tk.prune("R9", prev_state)
        if not read_only:
            log(f"  原理图清理: 器件 {pruned['schematic']['components']}，"
                f"导线 {pruned['schematic']['wires']}，标签 {pruned['schematic']['netLabels']}")
            log(f"  PCB 清理: 器件 {pruned['pcb']['components']}，走线 {pruned['pcb']['tracks']}")
        report["prune"] = pruned

        # ---------------- 2. 读取原理图（基线） ----------------
        banner("2. 读取原理图：器件 / 引脚几何 / 导线 / 网表（基线）")
        sch_data = tk.sch_read()
        s_sum = summarize_sch(sch_data)
        log(f"  器件 {s_sum['componentCount']}，导线 {s_sum['wireCount']}，网络符号 {s_sum['netFlagCount']}")
        log(f"  网表：器件 {s_sum['netlistComponentCount']}，引脚行 {s_sum['netlistPinRows']}，网络 {s_sum['netlistNets']}")
        log(f"  网表顶层键：{s_sum['netlistTopLevelKeys']}")
        report["schReadBaseline"] = {"summary": s_sum, "raw": sch_data}

        # ---------------- 3. 读取 PCB ----------------
        banner("3. 读取 PCB：器件 / 焊盘 / 走线 / 过孔 / 板框")
        pcb_data = tk.pcb_read()
        p_sum = summarize_pcb(pcb_data)
        log(f"  器件 {p_sum['counts']['components']}，焊盘 {p_sum['counts']['pads']}，"
            f"走线 {p_sum['counts']['lines']}，过孔 {p_sum['counts']['vias']}，网络 {p_sum['counts']['nets']}")
        if p_sum["outline"] and p_sum["outline"].get("bbox"):
            bb = p_sum["outline"]["bbox"]
            log(f"  板框 bbox: ({bb['minX']}, {bb['minY']}) ~ ({bb['maxX']}, {bb['maxY']}) mil")
        report["pcbRead"] = {"summary": p_sum, "raw": pcb_data}

        # 基线规则检查：写入前先跑一次，作为「改动导致 DRC/ERC 变化」的对照
        baseline_drc = tk.drc_check()
        baseline_erc = tk.erc_check()
        log(f"  基线 DRC: 门禁 {baseline_drc['gatePassed']} 状态 {baseline_drc['detailed'].get('state')} "
            f"违规 {baseline_drc['detailed'].get('totalCount')}")
        log(f"  基线 ERC: 门禁 {baseline_erc['gatePassed']} 条目 {baseline_erc['totalCount']} "
            f"{baseline_erc['byType']}")
        report["baseline"] = {"drc": baseline_drc, "erc": baseline_erc}

        if read_only:
            banner("4. 只读模式：跳过全部写入 / 复验 / 回滚步骤")
            log("  --read-only 已启用，本次只采集读取证据")
            report["readOnly"] = True
            return report

        # ---------------- 4. 原理图写入闭环 ----------------
        banner("4. 原理图侧修改：放置器件 -> 改参数 -> 加导线/网络标签 -> 回读网表")
        created = {}
        target_designator = "R901"
        add = tk.sch_add_component("0603WAF5101T5E", 600, 400, target_designator,
                                   {"Value": "5.1k"})
        created["component"] = add
        log(f"  放置 {add['designator']}  pin2=({add['pins'][1]['x']},{add['pins'][1]['y']})  "
            f"pin1=({add['pins'][0]['x']},{add['pins'][0]['y']})")

        upd = tk.sch_update_component(add["primitiveId"], {"Value": "9.9k"})
        log(f"  改参数 Value: {upd['before'].get('Value')} -> {upd['after'].get('Value')}")

        pin_left = next(p for p in add["pins"] if p["pinNumber"] == "1")
        pin_right = next(p for p in add["pins"] if p["pinNumber"] == "2")
        w1 = tk.sch_add_wire([[pin_left["x"], pin_left["y"]], [pin_left["x"] - 40, pin_left["y"]]], "AGENT_GND")
        w2 = tk.sch_add_wire([[pin_right["x"], pin_right["y"]], [pin_right["x"] + 40, pin_right["y"]]], "AGENT_VCC")
        log(f"  导线 {w1['primitiveId'][:8]} / {w2['primitiveId'][:8]}")
        nl1 = tk.sch_add_net_label("AGENT_GND", pin_left["x"] - 40, pin_left["y"])
        log(f"  网络标签 {nl1['net']} @ ({pin_left['x'] - 40},{pin_left['y']})")
        created.update({"wireLeft": w1, "wireRight": w2, "netLabel": nl1})

        sch_after = tk.sch_read()
        r901 = next((c for c in sch_after["components"] if c["designator"] == target_designator), None)
        r901_nets = {r["pinNumber"]: r["net"] for r in (sch_after["netlist"] or {}).get("rows", [])
                     if r.get("designator") == target_designator}
        log(f"  回读网表：{target_designator} 引脚网络 = {r901_nets}")
        report["schReadAfterWrite"] = {
            "summary": summarize_sch(sch_after),
            "raw": sch_after,
        }
        report["schWrite"] = {
            "created": created,
            "valueAfter": upd["after"].get("Value"),
            "netlistPinsAfter": r901_nets,
            "componentInReadback": bool(r901),
        }

        # ---------------- 5. PCB 写入闭环 ----------------
        banner("5. PCB 侧修改：放置器件 -> 移动器件/丝印 -> 建走线 -> 改线宽")
        pcb_created = {}

        # 5.1 沙箱板 PCB 初始为空，先放置一个器件（这本身也是 Act 能力实测）
        placed = tk.pcb_add_component("0603WAF5101T5E", 1, 300, 300, 0, designator="R901")
        pcb_created["component"] = placed
        log(f"  放置 {placed['designator']}（{placed['footprint']}）@ ({placed['x']},{placed['y']}) "
            f"焊盘 {[(p['padNumber'], p['x'], p['y']) for p in placed['pads']]}")
        orig_x, orig_y, orig_rot = placed["x"], placed["y"], placed["rotation"]

        # 5.2 移动器件
        move = tk.pcb_move_component(placed["primitiveId"], orig_x + 60, orig_y)
        log(f"  移动器件 ({move['before']['x']},{move['before']['y']}) -> "
            f"({move['after']['x']},{move['after']['y']})")

        # 5.3 移动丝印（位号 Attribute）
        silk = tk.pcb_find_silk(placed["designator"])
        silk_move = tk.pcb_move_silk(silk["primitiveId"], silk["x"] + 30, silk["y"] + 20)
        log(f"  移动丝印 {silk_move['value']} ({silk_move['before']['x']:.1f},{silk_move['before']['y']:.1f})"
            f" -> ({silk_move['after']['x']:.1f},{silk_move['after']['y']:.1f})")

        # 5.4 建走线 + 改线宽（走线必须用位置参数）
        track = tk.pcb_create_track("AGENT_PROBE", 1, (150, 200), (250, 200), 10)
        log(f"  新建走线 {track['primitiveId'][:8]} 宽 {track['lineWidth']} mil")
        widen = tk.pcb_modify_track(track["primitiveId"], {"lineWidth": 20})
        log(f"  改线宽 {widen['before']['lineWidth']} -> {widen['after']['lineWidth']} mil")

        # 5.5 回读 PCB，确认写入真的落到工程数据里
        pcb_after = tk.pcb_read()
        log(f"  回读：器件 {pcb_after['counts']['components']}，焊盘 {pcb_after['counts']['pads']}，"
            f"走线 {pcb_after['counts']['lines']}")
        # 5.6 区域查询：此时板内确有图元，结论才可信
        region = tk.pcb_region_probe()
        for label, v in region.items():
            if label == "component":
                continue
            state = "可用" if v.get("ok") else "不可用"
            log(f"  区域查询 [{state}] {label}: "
                + (f"命中 {v.get('count')} 个 {v.get('types')}" if v.get("ok") else v.get("error")))

        report["pcbWrite"] = {
            "created": pcb_created, "move": move, "silk": silk_move,
            "track": track, "widen": widen,
            "readbackCounts": pcb_after["counts"],
            "regionQuery": region,
        }

        # ---------------- 6. 规则检查复验 ----------------
        banner("6. 规则检查复验：DRC（改后） + ERC（改后）")
        drc_after = tk.drc_check()
        log(f"  DRC 门禁 {drc_after['gatePassed']}  状态 {drc_after['detailed'].get('state')}  "
            f"违规 {drc_after['detailed'].get('totalCount')}")
        for g in drc_after["detailed"].get("groups", []):
            if g.get("count"):
                log(f"    - {g['name']}: {g['count']}")
        erc_after = tk.erc_check()
        log(f"  ERC 门禁 {erc_after['gatePassed']}  条目 {erc_after['totalCount']}  "
            f"按类型 {erc_after['byType']}")
        report["verifyAfterWrite"] = {"drc": drc_after, "erc": erc_after}

        # ---------------- 7. 回滚并再次复验 ----------------
        banner("7. 回滚探测写入并再次复验")
        tk.pcb_move_component(placed["primitiveId"], orig_x, orig_y, orig_rot)
        tk.pcb_move_silk(silk["primitiveId"], silk["x"], silk["y"])
        tk.pcb_delete_tracks(cleanup_net="AGENT_PROBE")
        tk.pcb_delete_component(placed["primitiveId"])
        tk.sch_remove(component_id=add["primitiveId"],
                      wire_ids=[w1["primitiveId"], w2["primitiveId"]],
                      net_label_ids=[nl1["primitiveId"]], with_wires=True)
        log("  已回滚：PCB 器件归位并删除、丝印归位、走线删除、原理图器件/导线/标签删除")
        _save_pending([])  # 队列清空：本次探测没有留下任何残留
        log("  待清理队列已清空（下次运行将从干净基线开始）")

        drc_final = tk.drc_check()
        erc_final = tk.erc_check()
        log(f"  DRC 门禁 {drc_final['gatePassed']}  状态 {drc_final['detailed'].get('state')}  "
            f"违规 {drc_final['detailed'].get('totalCount')}")
        log(f"  ERC 门禁 {erc_final['gatePassed']}  条目 {erc_final['totalCount']}  "
            f"按类型 {erc_final['byType']}")
        report["verifyAfterRollback"] = {"drc": drc_final, "erc": erc_final}

        # ---------------- 8. 受限 API 负向验证 ----------------
        banner("8. 受限 / 未实现 API 负向验证")
        limits = tk.limit_probes(footprint_uuid=placed["footprint"] or "", component_id=add["primitiveId"])
        verdict_cn = {"available": "可用", "unavailable": "不可用", "missing": "不存在"}
        for k, v in limits.items():
            state = verdict_cn.get(v.get("verdict"), "不可用")
            detail = v.get("sample") if v.get("ok") else v.get("error")
            log(f"  [{state}] {k}: {str(detail)[:110]}")
        report["limitProbes"] = limits

        report["pendingQueue"] = _write_pending(created, pcb_created, placed, silk, track)

    finally:
        report["trace"] = [r.as_dict() for r in tk.trace]
        report["finishedAt"] = datetime.now().isoformat(timespec="seconds")
        if keep_session:
            log(f"\n  保留会话：{session}")
        else:
            try:
                cli.close(session)
                log(f"\n  会话已关闭：{session}")
                report["sessionClosed"] = True
            except Exception as exc:  # noqa: BLE001
                log(f"\n  会话关闭失败：{exc}")
                report["sessionClosed"] = False

    return report


def write_artifacts(report: dict) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = LOG_ROOT / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "run.log").write_text("\n".join(_LOG), encoding="utf-8")
    LOG_ROOT.mkdir(parents=True, exist_ok=True)
    (LOG_ROOT / "last_run.log").write_text("\n".join(_LOG), encoding="utf-8")
    return out_dir


def main() -> int:
    ap = argparse.ArgumentParser(description="嘉立创EDA专业版 Agent 闭环能力探测")
    ap.add_argument("--project", default=DEFAULT_PROJECT, help="工程名（默认 sandbox_demo）")
    ap.add_argument("--keep-session", action="store_true", help="保留无头会话")
    ap.add_argument("--read-only", action="store_true",
                    help="只读取，不写入 / 不复验 / 不回滚（用于采集真实工程的读取证据）")
    ap.add_argument("--emit-mcp-schema", action="store_true", help="只导出 MCP 工具定义")
    ap.add_argument("--mcp-out", default=str(WORKSPACE / "docs" / "mcp_tools.generated.json"))
    args = ap.parse_args()

    if args.emit_mcp_schema:
        p = emit_mcp_schema(Path(args.mcp_out))
        print(f"MCP 工具定义已导出: {p}（{len(TOOL_SCHEMAS)} 个工具）")
        return 0

    report = run_probe(args.project, args.keep_session, args.read_only)
    out_dir = write_artifacts(report)
    banner("完成")
    log(f"  报告：{out_dir / 'report.json'}")
    log(f"  日志：{out_dir / 'run.log'}")
    failed = [t for t in report.get("trace", []) if not t["ok"]]
    log(f"  工具调用 {len(report.get('trace', []))} 次，失败 {len(failed)} 次")
    return 0 if not failed else 2


if __name__ == "__main__":
    raise SystemExit(main())
