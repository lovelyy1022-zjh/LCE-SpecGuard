#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
嘉立创EDA专业版 (lceda-pro) PCB 侧 API 与生产资料导出能力探测
任务书 #002 / probe_pcb_and_export.py

探测目标
  1. 生产包导出能力：Gerber / 钻孔 / 坐标(CPL) / BOM / 网表 / IPC-D-356A 能否经无头 CLI
     一键落盘，落盘后文件的真实格式与字段是什么。
  2. PCB 源工程真值提取：焊盘 / 走线 / 圆弧 / 过孔 / 覆铜 / 器件 / 网表 / 层叠，
     哪些 API 真实可用、返回结构如何。

红线遵守
  - 全程不直接读写 .eprj3 内部文件；一切真值经 CLI invoke 调编辑器 API 取得。
  - 不盲信 doc api：先用运行时反射确认对象与方法存在，再实际调用确认返回结构。
  - 任何"打开/切换文档"之后，必须走 waitForDocumentReady + waitForAllDocsConsistent 屏障，
    涉及落盘再补 waitForPersistReady；不使用固定 sleep 代替屏障。
  - 工程 open 之后先轮询 DMT_Project.getReadyState() + dmt_Pcb.getAllPcbsInfo()：
    waitForReady(undefined) 在无头会话里会在工程尚未加载时立即返回，直接读会拿到 undefined。

实测结论（详见 docs/api_probe_notes.md）
  - 生产包可无对话框全自动落盘：getXxxFile() + sys_FileSystem.saveFileToFileSystem()。
  - PCB 侧 Source API 除 pcb_SourcePrimitiveComponent.addFromLibraryFile 外全部不存在，
    真值提取只能走画布 PCB_Primitive* + 文档屏障。
  - getGerberFile 的 layers 参数非空即静默返回 undefined（当前构建无法自定义层列表）。
  - getManufactureData / DFM 仅私有化部署；getIpc2581CFile 返回 2 字节空壳；EasyEDA 网表类型不可用。

用法
  python scripts/probe_pcb_and_export.py
  python scripts/probe_pcb_and_export.py --project "555呼吸灯板"
  python scripts/probe_pcb_and_export.py --session <已有 session id> --keep-session
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path

# ---------------------------------------------------------------- 常量

CLI = Path(r"D:\lceda-pro\lceda-pro.exe")
WORKSPACE = Path(__file__).resolve().parent.parent
TMP = WORKSPACE / "tmp" / "probe"
LOG_DIR = WORKSPACE / "logs" / "probe"
PROJECTS_ROOT = Path(os.path.expanduser(r"~\Documents\LCEDA-Pro\projects"))
DEFAULT_PROJECT = "555呼吸灯板"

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
    log("=" * 72)
    log(f"  {title}")
    log("=" * 72)


# ---------------------------------------------------------------- CLI 封装

def run_cli(args: list[str], timeout: int = 300) -> dict:
    """执行 lceda-pro 子命令，返回解析后的 JSON 信封。"""
    proc = subprocess.run(
        [str(CLI), *args], capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
    )
    raw = (proc.stdout or "").strip()
    if not raw:
        raise RuntimeError(
            f"CLI 无输出 (rc={proc.returncode}): {' '.join(args[:3])}...\n"
            f"stderr: {(proc.stderr or '').strip()[:400]}"
        )
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"CLI 输出非 JSON: {raw[:400]}") from exc


def invoke(session: str, name: str, code: str, args: dict | None = None,
           timeout_ms: int = 180000) -> dict:
    """以 --code-file 方式执行异步函数体，返回 invoke 信封的 value。"""
    TMP.mkdir(parents=True, exist_ok=True)
    code_file = TMP / f"{name}.js"
    code_file.write_text(code, encoding="utf-8")
    cmd = [
        "invoke", "--session", session,
        "--code-file", str(code_file).replace("\\", "/"),
        "--ext-uuid", "eda",
        "--timeout", str(timeout_ms),
    ]
    if args is not None:
        cmd += ["--args", json.dumps(args, ensure_ascii=False)]
    env = run_cli(cmd, timeout=timeout_ms // 1000 + 120)
    if not env.get("ok"):
        err = env.get("error", {})
        raise RuntimeError(f"{name} 调用失败: {err.get('code')} - {err.get('message')}")
    return env.get("value")


# ---------------------------------------------------------------- JS 片段

JS_ENV = r'''
// 工程刚 open 完，数据层仍在异步加载。DMT_Project.waitForReady(undefined) 在无头会话里
// 会在工程尚未加载时立即返回，因此改为显式轮询 getReadyState + 文档列表，直到就绪。
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const t0 = Date.now();
const timeline = [];
let project = null, pcbs = [], boards = [], readyState = 'unknown';
while (Date.now() - t0 < 60000) {
  try { readyState = await eda.dmt_Project.getReadyState(); } catch (e) { readyState = 'THROW'; }
  try { project = await eda.dmt_Project.getCurrentProjectInfo(); } catch (e) { project = null; }
  try { pcbs = (await eda.dmt_Pcb.getAllPcbsInfo()) || []; } catch (e) { pcbs = []; }
  try { boards = (await eda.dmt_Board.getAllBoardsInfo()) || []; } catch (e) { boards = []; }
  timeline.push({ ms: Date.now() - t0, readyState, hasProject: !!project, pcbs: pcbs.length, boards: boards.length });
  if (project && pcbs.length > 0) break;
  await sleep(500);
}
return {
  editorVersion: eda.sys_Environment.getEditorCurrentVersion(),
  isClient: eda.sys_Environment.isClient(),
  halfOffline: eda.sys_Environment.isHalfOfflineMode(),
  readyState,
  project: project ? { uuid: project.uuid, name: project.name, friendlyName: project.friendlyName } : null,
  pcbs: pcbs.map(x => ({ uuid: x.uuid, name: x.name })),
  boards: boards.length,
  bootTimeline: timeline,
};
'''

JS_NAMESPACE = r'''
const methodNames = (o) => {
  const s = new Set();
  let p = o;
  while (p && p !== Object.prototype) {
    for (const n of Object.getOwnPropertyNames(p)) {
      if (n === 'constructor') continue;
      try { if (typeof o[n] === 'function') s.add(n); } catch (e) {}
    }
    p = Object.getPrototypeOf(p);
  }
  return [...s].sort();
};
const keys = Object.keys(eda).sort();
const interesting = keys.filter(k => k.startsWith('pcb_') || k.startsWith('dmt_Source'));
const out = { pcbObjects: {}, sourceObjects: {} };
for (const k of interesting) {
  if (!eda[k]) continue;
  const ms = methodNames(eda[k]);
  if (k.startsWith('pcb_')) out.pcbObjects[k] = ms;
  else out.sourceObjects[k] = ms;
}
// PCB 侧 Source API 家族存在性（alpha 类：help 查不到，运行时可能暴露）
const sourceFamily = ['pcb_SourcePrimitiveComponent', 'pcb_SourceDocument', 'pcb_SourcePrimitivePad',
  'pcb_SourcePrimitiveTrack', 'pcb_SourcePrimitiveVia', 'pcb_SourcePrimitiveNet', 'pcb_SourceNet',
  'pcb_SourceLayer', 'pcb_SourcePrimitive', 'pcb_SourcePrimitivePour', 'pcb_SourcePrimitiveRegion'];
out.pcbSourceProbe = {};
for (const k of sourceFamily) {
  const o = eda[k];
  out.pcbSourceProbe[k] = (o === undefined) ? 'UNDEFINED'
    : (o === null ? 'NULL' : { methods: methodNames(o) });
}
return out;
'''

JS_BARRIERS = r'''
const out = { steps: [] };
const t0 = () => Date.now();
const pcb = (await eda.dmt_Pcb.getAllPcbsInfo())[0];
let t = t0();
const tabId = await eda.dmt_EditorControl.openDocument(pcb.uuid);
out.steps.push({ step: 'openDocument', ms: t0() - t, tabId: tabId || null });
t = t0();
const ready = await eda.dmt_EditorControl.waitForDocumentReady(tabId || pcb.uuid, 60000);
out.steps.push({ step: 'waitForDocumentReady', ms: t0() - t, ready });
t = t0();
const consistent = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
out.steps.push({ step: 'waitForAllDocsConsistent', ms: t0() - t, ok: consistent.ok, timeout: consistent.timeout });
const projectId = (await eda.dmt_Project.getCurrentProjectInfo()).uuid;
t = t0();
const persist = await eda.sch_SourceDocument.waitForPersistReady({ projectId, timeoutMs: 60000 });
out.steps.push({ step: 'waitForPersistReady', ms: t0() - t, ok: persist.ok,
  notApplicable: !!persist.notApplicable,
  pendingDocs: persist.value ? persist.value.pendingDocs.length : null,
  isFolder: persist.value ? persist.value.isFolder : null });
out.pcbUuid = pcb.uuid;
return out;
'''

JS_EXTRACT = r'''
const st = (o, k) => { const f = o['getState_' + k]; return typeof f === 'function' ? f.call(o) : null; };
const out = {};

const pads = await eda.pcb_PrimitivePad.getAll();
const lines = await eda.pcb_PrimitiveLine.getAll();
const arcs = await eda.pcb_PrimitiveArc.getAll();
const vias = await eda.pcb_PrimitiveVia.getAll();
const pours = await eda.pcb_PrimitivePour.getAll();
const poured = await eda.pcb_PrimitivePoured.getAll();
const comps = await eda.pcb_PrimitiveComponent.getAll();
const nets = await eda.pcb_Net.getAllNets();
const layers = await eda.pcb_Layer.getAllLayers();
const stackup = await eda.pcb_Layer.getStackup();

const count = (arr, key) => arr.reduce((m, o) => { const v = String(st(o, key)); m[v] = (m[v] || 0) + 1; return m; }, {});

out.counts = {
  pads: pads.length, lines: lines.length, arcs: arcs.length, vias: vias.length,
  pours: pours.length, poured: poured.length, components: comps.length,
  nets: nets.length, layers: layers.length,
};

out.pads = {
  shapeHist: pads.reduce((m, p) => { const pad = st(p, 'Pad'); const s = String(pad ? pad[0] : 'UNKNOWN'); m[s] = (m[s] || 0) + 1; return m; }, {}),
  layerHist: count(pads, 'Layer'),
  throughHole: pads.filter(p => st(p, 'Hole')).length,
  sample: pads.slice(0, 3).map(p => ({
    primitiveId: st(p, 'PrimitiveId'), padNumber: st(p, 'PadNumber'), net: st(p, 'Net'),
    layer: st(p, 'Layer'), x: st(p, 'X'), y: st(p, 'Y'), rotation: st(p, 'Rotation'),
    pad: st(p, 'Pad'), hole: st(p, 'Hole'), metallization: st(p, 'Metallization'),
    solderMask: st(p, 'SolderMaskAndPasteMaskExpansion'),
  })),
};

out.tracks = {
  widthHist: count(lines, 'LineWidth'),
  layerHist: count(lines, 'Layer'),
  sample: lines.slice(0, 3).map(l => ({
    primitiveId: st(l, 'PrimitiveId'), layer: st(l, 'Layer'), net: st(l, 'Net'),
    start: [st(l, 'StartX'), st(l, 'StartY')], end: [st(l, 'EndX'), st(l, 'EndY')],
    width: st(l, 'LineWidth'),
  })),
  arcCount: arcs.length,
  arcSample: arcs.slice(0, 2).map(a => ({
    primitiveId: st(a, 'PrimitiveId'), net: st(a, 'Net'), layer: st(a, 'Layer'),
    start: [st(a, 'StartX'), st(a, 'StartY')], end: [st(a, 'EndX'), st(a, 'EndY')],
    width: st(a, 'LineWidth'),
  })),
};

out.vias = {
  sample: vias.slice(0, 3).map(v => ({
    primitiveId: st(v, 'PrimitiveId'), net: st(v, 'Net'),
    x: st(v, 'X'), y: st(v, 'Y'),
    diameter: st(v, 'Diameter'), holeDiameter: st(v, 'HoleDiameter'),
    viaType: st(v, 'ViaType'), blindViaName: st(v, 'DesignRuleBlindViaName'),
  })),
  typeHist: count(vias, 'ViaType'),
};

out.pours = {
  items: pours.map(p => ({
    primitiveId: st(p, 'PrimitiveId'), net: st(p, 'Net'), layer: st(p, 'Layer'),
    pourName: st(p, 'PourName'), priority: st(p, 'PourPriority'),
    fillMethod: st(p, 'PourFillMethod'),
    polygonHead: JSON.stringify(st(p, 'ComplexPolygon')).slice(0, 160),
  })),
  poured: poured.map(p => ({
    primitiveId: st(p, 'PrimitiveId'), layer: st(p, 'Layer'),
    fillRegions: (st(p, 'PourFills') || []).length,
  })),
};

// 器件：位号 / 封装 / 坐标 / 层 / 旋转角 / 焊盘清单
const compDetail = [];
for (const c of comps) {
  const pins = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(st(c, 'PrimitiveId'));
  compDetail.push({
    primitiveId: st(c, 'PrimitiveId'),
    designator: st(c, 'Designator'),
    footprint: (st(c, 'Footprint') || {}).name,
    layer: st(c, 'Layer'),
    x: st(c, 'X'), y: st(c, 'Y'),
    rotation: st(c, 'Rotation'),
    addIntoBom: st(c, 'AddIntoBom'),
    uniqueId: st(c, 'UniqueId'),
    padCount: (pins || []).length,
    pads: (pins || []).map(p => ({
      padNumber: st(p, 'PadNumber'), net: st(p, 'Net'),
      x: st(p, 'X'), y: st(p, 'Y'), rotation: st(p, 'Rotation'),
      layer: st(p, 'Layer'), shape: st(p, 'Pad') ? st(p, 'Pad')[0] : null,
    })),
  });
}
out.components = {
  rotationHist: count(comps, 'Rotation'),
  layerHist: count(comps, 'Layer'),
  sample: compDetail.slice(0, 4),
  rotated: compDetail.filter(c => c.rotation !== 0).slice(0, 3),
  total: compDetail.length,
};

out.nets = {
  names: nets.map(n => n.net).slice(0, 40),
  total: nets.length,
  sample: nets.slice(0, 5),
};

out.layers = {
  total: layers.length,
  sample: layers.slice(0, 8).map(l => ({ id: l.id, name: l.name, type: l.type })),
  stackup: (stackup.layers || []).map(l => ({ layerId: l.layerId, name: l.layerName, type: l.layerType, kind: l.kind, thickness: l.thickness })),
  stackupTotal: stackup.totalThickness,
  stackupUnit: stackup.unit,
};

// 网表（Ground Truth）
// PCB_Net.getNetlist() 返回嘉立创 EDA 专业版网表 JSON：顶层是
// version / projectId / components / designRule / netClass / ...；
// 连接关系不在 nets 字段里，而在 components[uniqueId].pinInfoMap[pinNumber].net。
try {
  const raw = await eda.pcb_Net.getNetlist();
  const parsed = typeof raw === 'string' ? JSON.parse(raw) : raw;
  const comps = parsed.components || {};
  const uidList = Object.keys(comps);
  const pinRows = [];
  for (const uid of uidList) {
    const c = comps[uid] || {};
    const designator = (c.props || {}).Designator || null;
    const pins = c.pinInfoMap || {};
    for (const pn of Object.keys(pins)) {
      pinRows.push({ uniqueId: uid, designator, pinNumber: pn,
        pinName: pins[pn].name || '', net: pins[pn].net || null });
    }
  }
  const netNames = [...new Set(pinRows.map(r => r.net).filter(Boolean))];
  out.netlist = {
    format: parsed.version || null,
    topKeys: Object.keys(parsed),
    components: uidList.length,
    pins: pinRows.length,
    netsFromPins: netNames.length,
    designRuleNets: Object.keys(parsed.designRule || {}).length,
    samplePins: pinRows.slice(0, 6),
    sampleComponent: uidList.length ? {
      uniqueId: uidList[0],
      props: Object.keys((comps[uidList[0]] || {}).props || {}).slice(0, 12),
    } : null,
  };
} catch (e) {
  out.netlist = { error: String(e && e.message || e).slice(0, 200) };
}

// 空间查询（findPrimitives 分页）
const fp = await eda.pcb_Primitive.findPrimitives({ types: ['Pad'], limit: 3 });
out.findPrimitives = { total: fp.total, hasMore: fp.hasMore, cursor: !!fp.nextCursor, sample: (fp.items || [])[0] };
return out;
'''

JS_EXPORT = r'''
const dir = __CLI__.args.dir;
const out = { dir, steps: [] };
const st = (o, k) => { const f = o['getState_' + k]; return typeof f === 'function' ? f.call(o) : null; };
const save = async (step, factory, fileName) => {
  const t = Date.now();
  try {
    const f = await factory();
    if (!f) { out.steps.push({ step, ok: false, err: 'API 返回 undefined' }); return; }
    const written = await eda.sys_FileSystem.saveFileToFileSystem(dir, f, fileName);
    out.steps.push({ step, ok: true, apiName: f.name || null, size: f.size, type: f.type || null,
      savedAs: fileName, written, ms: Date.now() - t });
  } catch (e) {
    out.steps.push({ step, ok: false, err: String(e && e.message || e).slice(0, 200), ms: Date.now() - t });
  }
};
const M = eda.pcb_ManufactureData;

await save('gerber', () => M.getGerberFile('PROBE_Gerber'), 'PROBE_Gerber.zip');
await save('pickAndPlace_csv', () => M.getPickAndPlaceFile('PROBE_PnP', 'csv', 'mm'), 'PROBE_PnP.csv');
await save('pickAndPlace_xlsx', () => M.getPickAndPlaceFile('PROBE_PnP', 'xlsx', 'mm'), 'PROBE_PnP.xlsx');
await save('bom_xlsx', () => M.getBomFile('PROBE_BOM', 'xlsx'), 'PROBE_BOM.xlsx');
await save('bom_csv', () => M.getBomFile('PROBE_BOM', 'csv'), 'PROBE_BOM.csv');
await save('netlist_enet', () => M.getNetlistFile('PROBE_Netlist', 'JLCEDA'), 'PROBE_Netlist.enet');
await save('netlist_protel2', () => M.getNetlistFile('PROBE_Netlist', 'Protel2'), 'PROBE_Netlist.net');
await save('ipcD356A', () => M.getIpcD356AFile('PROBE_IPC356'), 'PROBE_IPC356.d356');
await save('testPoint', () => M.getTestPointFile('PROBE_TP', 'csv'), 'PROBE_TP.csv');

// 负向能力边界：必须证明"不可用"而不只是"没人试"
try {
  const f = await M.getManufactureData();
  out.steps.push({ step: 'getManufactureData', ok: !!f, note: '一键制造包（仅私有化部署）', size: f ? f.size : null });
} catch (e) {
  out.steps.push({ step: 'getManufactureData', ok: false,
    err: String(e && e.message || e).slice(0, 200), note: '一键制造包（仅私有化部署）' });
}
return out;
'''

JS_EXPORT_PROBE2 = r'''
const out = { steps: [] };
const M = eda.pcb_ManufactureData;
const tryIt = async (name, fn) => {
  try {
    const v = await fn();
    out.steps.push({ name, ok: true,
      v: v === undefined ? 'undefined' : (v && v.size !== undefined ? { name: v.name, size: v.size } : String(v).slice(0, 120)) });
  } catch (e) {
    out.steps.push({ name, ok: false, err: String(e && e.message || e).slice(0, 160) });
  }
};

// ---- Gerber 参数矩阵：验证"自定义层列表"这条路径是否真的可用 ----
await tryIt('gerber_no_args', () => M.getGerberFile());
await tryIt('gerber_layers_empty', () => M.getGerberFile('G0', false, 'mm',
  { integerNumber: 4, decimalNumber: 5 },
  { metallicDrillingInformation: true, nonMetallicDrillingInformation: true, drillTable: true, flyingProbeTestingFile: false }, []));
await tryIt('gerber_layers_top_only', () => M.getGerberFile('G1', false, 'mm',
  { integerNumber: 4, decimalNumber: 5 },
  { metallicDrillingInformation: true, nonMetallicDrillingInformation: true, drillTable: true, flyingProbeTestingFile: false },
  [{ layerId: 1, isMirror: false }]));
await tryIt('gerber_layers_top_bottom_outline', () => M.getGerberFile('G2', false, 'mm',
  { integerNumber: 4, decimalNumber: 5 },
  { metallicDrillingInformation: true, nonMetallicDrillingInformation: true, drillTable: true, flyingProbeTestingFile: false },
  [{ layerId: 1, isMirror: false }, { layerId: 2, isMirror: false }, { layerId: 11, isMirror: false }]));
await tryIt('gerber_layer_invalid_999', () => M.getGerberFile('G9', false, 'mm', undefined, undefined,
  [{ layerId: 999, isMirror: false }]));
await tryIt('gerber_inch', () => M.getGerberFile('G_inch', false, 'inch', { integerNumber: 3, decimalNumber: 5 }));
await tryIt('gerber_colorSilkscreen', () => M.getGerberFile('G_color', true));
await tryIt('gerber_objects_only', () => M.getGerberFile('G_obj', false, 'mm', undefined, undefined, undefined,
  ['Pad', 'Via', 'Track', 'BoardOutline', 'CopperFilled']));

// ---- 其它生产资料格式 ----
await tryIt('dxf', () => M.getDxfFile('PROBE_DXF'));
await tryIt('odbpp', () => M.getOpenDatabaseDoublePlusFile('PROBE_ODB'));
await tryIt('ipc2581c', () => M.getIpc2581CFile('PROBE_IPC2581'));
await tryIt('flyingProbe', () => M.getFlyingProbeTestFile());
await tryIt('altium', () => M.getAltiumDesignerFile());
await tryIt('padsFile', () => M.getPadsFile());
await tryIt('pcbInfo', () => M.getPcbInfoFile());
await tryIt('interactiveBom', () => M.getInteractiveBomFile());
await tryIt('pnp_mil', () => M.getPickAndPlaceFile('P_mil', 'csv', 'mil'));

// ---- 网表格式矩阵（哪些枚举值真的产出文件）----
await tryIt('netlist_JLCEDA', () => M.getNetlistFile('N_JLCEDA', 'JLCEDA'));
await tryIt('netlist_Protel2', () => M.getNetlistFile('N_Protel2', 'Protel2'));
await tryIt('netlist_DISA', () => M.getNetlistFile('N_DISA', 'DISA'));
await tryIt('netlist_DISASIM', () => M.getNetlistFile('N_DISASIM', 'DSNET'));
await tryIt('netlist_Allegro', () => M.getNetlistFile('N_ALG', 'Allegro'));
await tryIt('netlist_PADS', () => M.getNetlistFile('N_PADS', 'PADS'));
await tryIt('netlist_EasyEDA', () => M.getNetlistFile('N_EasyEDA', 'EasyEDA'));
return out;
'''

JS_DFM_DRC = r'''
const out = {};
const T = async (n, fn) => { try { out[n] = { ok: true, v: await fn() }; } catch (e) { out[n] = { ok: false, err: String(e && e.message || e).slice(0, 200) }; } };
await T('drcCheck', async () => ({ passed: await eda.pcb_Drc.check(true, false, false) }));
await T('drcDetailed', async () => { const r = await eda.pcb_Drc.checkDetailed({ includeGroups: true }); return { state: r.state, totalCount: r.totalCount, failedItems: r.failedItems, groups: r.groups || null }; });
await T('netRules', async () => { const r = await eda.pcb_Drc.getNetRules(); return { n: r.length, fields: Object.keys(r[0] || {}) }; });
await T('dfmAvailability', async () => await eda.pcb_Dfm.getDfmAvailability());
await T('regionQuery', async () => { try { const r = await eda.pcb_Document.getPrimitivesInRegion(0, 2000, 2000, 0); return { ok: true, n: Array.isArray(r) ? r.length : String(r) }; } catch (e) { return 'THROW: ' + String(e && e.message || e).slice(0, 120); } });
return out;
'''


# ---------------------------------------------------------------- 磁盘校验

def verify_artifacts(out_dir: Path) -> dict:
    """对落盘文件做真实校验（不只是看返回值）。"""
    report: dict = {"files": [], "gerberLayers": [], "pickAndPlaceHead": None,
                    "bomNote": None, "ipc356Head": None, "netlistHead": None}
    if not out_dir.exists():
        return report
    for f in sorted(out_dir.iterdir()):
        if f.is_file():
            report["files"].append({"name": f.name, "bytes": f.stat().st_size})

    gerber = out_dir / "PROBE_Gerber.zip"
    if gerber.exists():
        with zipfile.ZipFile(gerber) as z:
            report["gerberLayers"] = [{"name": i.filename, "bytes": i.file_size} for i in z.infolist()]

    pnp = out_dir / "PROBE_PnP.csv"
    if pnp.exists():
        raw = pnp.read_bytes()
        text = raw.decode("utf-16-le", errors="replace").lstrip("\ufeff")
        lines = [ln for ln in text.splitlines() if ln.strip()]
        report["pickAndPlaceHead"] = {
            "bom": raw[:2].hex(),
            "encoding": "utf-16-le" if raw[:2] == b"\xff\xfe" else "unknown",
            "header": lines[0].split("\t") if lines else [],
            "rows": len(lines) - 1,
            "firstRow": lines[1].split("\t") if len(lines) > 1 else [],
        }

    ipc = out_dir / "PROBE_IPC356.d356"
    if ipc.exists():
        head = ipc.read_text(encoding="utf-8", errors="replace").splitlines()
        report["ipc356Head"] = head[:16]

    enet = out_dir / "PROBE_Netlist.enet"
    if enet.exists():
        txt = enet.read_text(encoding="utf-8", errors="replace")
        report["netlistHead"] = txt[:200]
        try:
            report["netlistParsed"] = {
                "version": json.loads(txt).get("version"),
                "components": len(json.loads(txt).get("components", {})),
            }
        except Exception:
            report["netlistParsed"] = "非 JSON 或解析失败"

    bom = out_dir / "PROBE_BOM.xlsx"
    if bom.exists():
        with bom.open("rb") as fh:
            report["bomNote"] = {"zipMagic": fh.read(2) == b"PK", "bytes": bom.stat().st_size}
    return report


# ---------------------------------------------------------------- 主流程

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default=DEFAULT_PROJECT)
    ap.add_argument("--session", default=None, help="复用已有 session（不给则自行 open/close）")
    ap.add_argument("--keep-session", action="store_true")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = Path(args.out) if args.out else LOG_DIR / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    report: dict = {"stamp": stamp, "cli": str(CLI), "outDir": str(out_dir)}

    session = args.session
    own_session = False

    try:
        banner("步骤 1 / 环境与桥接")
        doc = run_cli(["doctor"], timeout=60)
        mode = run_cli(["mode", "query"], timeout=60)
        report["doctor"] = doc.get("value")
        report["mode"] = mode.get("value")
        log(f"doctor      : {json.dumps(doc.get('value'), ensure_ascii=False)}")
        log(f"mode query  : {json.dumps(mode.get('value'), ensure_ascii=False)}")
        if not (doc.get("value") or {}).get("connected"):
            raise RuntimeError("编辑器未运行（doctor.connected=false），请人工启动客户端")

        if not session:
            banner("步骤 2 / 打开探测工程（无头会话）")
            proj_dir = PROJECTS_ROOT / args.project
            proj_file = proj_dir / f"{args.project}.eprj3"
            if not proj_file.exists():
                raise RuntimeError(f"工程不存在: {proj_file}")
            env = run_cli(["open", "--path", str(proj_file).replace("\\", "/"),
                           "--headless", "true"], timeout=180)
            if not env.get("ok"):
                raise RuntimeError(f"open 失败: {env.get('error')}")
            session = env["value"]["sessionId"]
            own_session = True
            log(f"session     : {session}")
            log(f"project     : {proj_file}")

        banner("步骤 3 / 编辑器运行时信息")
        info = invoke(session, "probe_env", JS_ENV)
        report["env"] = info
        log(f"编辑器 {info['editorVersion']}  isClient={info['isClient']}  halfOffline={info['halfOffline']}  "
            f"readyState={info['readyState']}")
        log(f"工程: {(info['project'] or {}).get('friendlyName')}  PCB: {[p['name'] for p in info['pcbs']]}  Board 数: {info['boards']}")
        log("启动时序(工程 open 后的就绪轮询):")
        for s in info["bootTimeline"]:
            log(f"  {s['ms']:>6} ms  readyState={s['readyState']:<9} project={s['hasProject']} pcbs={s['pcbs']} boards={s['boards']}")

        banner("步骤 4 / 命名空间反射（doc api 之外的真相）")
        ns = invoke(session, "probe_namespace", JS_NAMESPACE)
        report["namespace"] = ns
        log(f"pcb_* 对象 {len(ns['pcbObjects'])} 个: {', '.join(sorted(ns['pcbObjects']))}")
        log("PCB 侧 Source 家族存在性:")
        for k, v in ns["pcbSourceProbe"].items():
            log(f"  {k:32s} -> {v if isinstance(v, str) else v['methods']}")

        banner("步骤 5 / 等待屏障（打开文档后必须走）")
        barriers = invoke(session, "probe_barriers", JS_BARRIERS)
        report["barriers"] = barriers
        for s in barriers["steps"]:
            log(f"  {s['step']:26s} {s.get('ms')} ms  {json.dumps({k: v for k, v in s.items() if k not in ('step', 'ms')}, ensure_ascii=False)}")

        banner("步骤 6 / PCB 源工程真值提取")
        ext = invoke(session, "probe_extract", JS_EXTRACT, timeout_ms=300000)
        report["extract"] = ext
        log(f"图元计数: {json.dumps(ext['counts'], ensure_ascii=False)}")
        log(f"焊盘外形分布: {json.dumps(ext['pads']['shapeHist'], ensure_ascii=False)}  "
            f"层分布: {json.dumps(ext['pads']['layerHist'], ensure_ascii=False)}  通孔焊盘: {ext['pads']['throughHole']}")
        log(f"走线线宽: {json.dumps(ext['tracks']['widthHist'], ensure_ascii=False)}  "
            f"层分布: {json.dumps(ext['tracks']['layerHist'], ensure_ascii=False)}")
        log(f"器件旋转角分布: {json.dumps(ext['components']['rotationHist'], ensure_ascii=False)}  "
            f"层分布: {json.dumps(ext['components']['layerHist'], ensure_ascii=False)}")
        log(f"网络数: {ext['nets']['total']}  层数: {ext['layers']['total']}  "
            f"板厚: {ext['layers']['stackupTotal']} {ext['layers']['stackupUnit']}")
        nl = ext["netlist"]
        log(f"网表(Ground Truth): 格式={nl.get('format')} 器件={nl.get('components')} "
            f"引脚行={nl.get('pins')} 网络={nl.get('netsFromPins')} 顶层键={nl.get('topKeys')}")
        for r in (nl.get("samplePins") or [])[:4]:
            log("  " + json.dumps(r, ensure_ascii=False))
        log("焊盘样本:")
        for p in ext["pads"]["sample"]:
            log("  " + json.dumps(p, ensure_ascii=False))
        log("器件样本（含旋转角）:")
        for c in ext["components"]["sample"][:2]:
            log("  " + json.dumps({k: c[k] for k in ("designator", "footprint", "layer", "x", "y", "rotation", "padCount")}, ensure_ascii=False))

        banner("步骤 7 / 生产包导出（无头落盘）")
        exp = invoke(session, "probe_export", JS_EXPORT, {"dir": str(out_dir).replace("\\", "/") + "/"},
                     timeout_ms=300000)
        report["export"] = exp
        for s in exp["steps"]:
            log(f"  {s['step']:20s} " + json.dumps({k: v for k, v in s.items() if k != "step"}, ensure_ascii=False))

        banner("步骤 8 / 导出能力边界（参数变体与负向验证）")
        exp2 = invoke(session, "probe_export2", JS_EXPORT_PROBE2, timeout_ms=300000)
        report["exportProbe2"] = exp2
        for s in exp2["steps"]:
            log(f"  {s['name']:24s} ok={s['ok']}  {json.dumps(s.get('v') or s.get('err'), ensure_ascii=False)}")

        banner("步骤 9 / DRC / DFM / 区域查询")
        dd = invoke(session, "probe_drc", JS_DFM_DRC, timeout_ms=180000)
        report["drc"] = dd
        log(json.dumps(dd, ensure_ascii=False, indent=2)[:1500])

        banner("步骤 10 / 落盘校验（不看返回值，看文件）")
        ver = verify_artifacts(out_dir)
        report["verify"] = ver
        log("文件清单:")
        for f in ver["files"]:
            log(f"  {f['name']:26s} {f['bytes']:>9} bytes")
        log("Gerber 包内层文件:")
        for g in ver["gerberLayers"]:
            log(f"  {g['name']:40s} {g['bytes']:>9}")
        if ver["pickAndPlaceHead"]:
            ph = ver["pickAndPlaceHead"]
            log(f"坐标文件: BOM 魔数={ph['bom']} 编码={ph['encoding']} 行数={ph['rows']}")
            log(f"  表头: {ph['header']}")
            log(f"  首行: {ph['firstRow']}")
        if ver["ipc356Head"]:
            log("IPC-D-356A 头:")
            for ln in ver["ipc356Head"][:6]:
                log(f"  {ln}")

        report["ok"] = True
    except Exception as exc:  # noqa: BLE001
        report["ok"] = False
        report["error"] = f"{type(exc).__name__}: {exc}"
        log("")
        log(f"[FAIL] {report['error']}")
    finally:
        if own_session and session and not args.keep_session:
            try:
                run_cli(["session", "close", "--session", session, "--destroy"], timeout=60)
                log("")
                log(f"session 已关闭: {session}")
            except Exception as exc:  # noqa: BLE001
                log(f"[WARN] 关闭 session 失败: {exc}")
        report_path = out_dir / "probe_report.json"
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        (LOG_DIR / "last_run.log").write_text("\n".join(_LOG), encoding="utf-8")
        log("")
        log(f"报告: {report_path}")

    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())