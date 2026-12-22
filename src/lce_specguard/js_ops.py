# -*- coding: utf-8 -*-
"""在编辑器里执行的 JavaScript 片段集合。

为什么单独一个模块
    这些片段是**运行在编辑器渲染进程**里的代码，不是 Python。集中管理便于：
    - 评审时逐段审计（每段都对应一个确定性能力）
    - 避免在 toolkit 里堆几百行内联字符串
    - 统一注入 `must()` / `barriers()` / `openDoc()` 三个基础设施

红线（每段都遵守）
    - 引脚坐标只信 `sch_SourcePin.getGeometry()`
    - 网络符号字段名是 `type`
    - 删除顺序：标签/符号 -> 导线 -> 器件
    - 写入后必须走 `barriers()`（落盘 + 拓扑刷新双屏障）
"""

from __future__ import annotations

# ---------------------------------------------------------------- 基础设施

PREAMBLE = r"""
const A = __CLI__.args || {};

// 统一失败语义：Source API 返回 ok:false 就抛错，让 invoke 层感知为业务失败
const must = (r, what) => {
  if (!r || r.ok !== true) {
    const e = (r && r.error) || {};
    throw new Error(what + ' 失败: ' + (e.code || '?') + ' - ' + (e.message || '?'));
  }
  return r.value;
};

// 双等待屏障：落盘 + 画布/拓扑刷新。严禁用固定 sleep 代替。
const barriers = async (projectId) => {
  const p = await eda.sch_SourceDocument.waitForPersistReady({ projectId });
  const c = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
  return {
    persist: p && p.ok ? { ...(p.value && typeof p.value === 'object' ? p.value : {}), ok: true } : { ok: false, error: p && p.error },
    consistent: c ? { ok: c.ok, timeout: c.timeout, startTime: c.startTime, endTime: c.endTime } : null,
  };
};

// 打开画布文档并等就绪（画布 API 的前置条件）
const openDoc = async (uuid) => {
  let tab = await eda.dmt_EditorControl.openDocument(uuid);
  if (!tab) {
    // 同会话重复 open 偶发返回 undefined，重试一次（这是重试，不是等待屏障）
    await new Promise(r => setTimeout(r, 300));
    tab = await eda.dmt_EditorControl.openDocument(uuid);
  }
  if (!tab) throw new Error('openDocument 返回 undefined: ' + uuid);
  await eda.dmt_EditorControl.waitForDocumentReady(tab, 60000);
  const c = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
  return { tab, consistent: c && c.ok };
};
"""


def op(body: str) -> str:
    """把一段函数体拼成完整可执行片段。"""
    return PREAMBLE + body


# ---------------------------------------------------------------- 状态感知

BOOT = r"""
// 工程 open 后不能立刻读。这里的 sleep 只是**轮询间隔**，退出条件由就绪状态决定。
// 紧循环会饿死工程加载任务：实测无让出的 while 跑 90s 仍拿不到 project。
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const deadline = Date.now() + 240000;
const timeline = [];
let project = null, pcbs = [], boards = [], schematics = [];
while (Date.now() < deadline) {
  let rs = 'unknown';
  try { rs = await eda.dmt_Project.getReadyState(); } catch (e) { rs = 'THROW:' + e.message; }
  try { project = await eda.dmt_Project.getCurrentProjectInfo(); } catch (e) { project = null; }
  try { pcbs = (await eda.dmt_Pcb.getAllPcbsInfo()) || []; } catch (e) { pcbs = []; }
  try { boards = (await eda.dmt_Board.getAllBoardsInfo()) || []; } catch (e) { boards = []; }
  try { schematics = (await eda.dmt_Schematic.getAllSchematicsInfo()) || []; } catch (e) { schematics = []; }
  timeline.push({ ms: Date.now() - 0, readyState: rs, hasProject: !!project,
                  pcbs: pcbs.length, schematics: schematics.length });
  if (project && pcbs.length > 0 && schematics.length > 0) break;
  await sleep(400);
}
if (!project) {
  throw new Error('工程未就绪：getCurrentProjectInfo 始终为 undefined；时间线=' + JSON.stringify(timeline));
}
// 文档列表可能比 project 更晚就绪（实测 project 3s 出现，boards/schematics 还要再等）。
// 绝不能带着空文档列表返回，否则上层会读到 0 器件 0 网络的假数据。
if (!schematics.length) {
  throw new Error('工程文档未就绪：schematics 为空；时间线=' + JSON.stringify(timeline));
}
if (!pcbs.length) {
  throw new Error('工程文档未就绪：pcbs 为空；时间线=' + JSON.stringify(timeline));
}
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
};
"""

BARRIERS_ONLY = r"""
return { barriers: await barriers(A.projectId) };
"""


# ---------------------------------------------------------------- 原理图读取

# 任务书 06 R4 整改 1：现场身份的唯一权威来源。
# 只读调用编辑器接口取当前工程 UUID，**不使用请求参数、不读缓存**。
CURRENT_PROJECT = r"""
let project = null;
try { project = await eda.dmt_Project.getCurrentProjectInfo(); } catch (e) { project = null; }
const liveId = (project && (project.uuid || project.id)) || null;
return {
  projectId: liveId,
  projectName: (project && (project.name || project.title)) || null,
  requestedProjectId: (A && A.requestedProjectId) || null,
  matchesRequest: liveId && A && A.requestedProjectId ? liveId === A.requestedProjectId : null,
  source: 'dmt_Project.getCurrentProjectInfo',
};
"""


SCH_READ = r"""
// 图页 uuid 在多 Board 工程里可能失效（切页后重建）。
// 任务书 06 R3 整改 1：优先按 pageUuid 选页（权威），并核对名称；
// 仅在未提供 pageUuid 时才退回按名称匹配，避免「同名异页」读错页。
const schs = (await eda.dmt_Schematic.getAllSchematicsInfo()) || [];
let sch = null, pg = null;
if (A.pageUuid) {
  for (const s of schs) {
    for (const p of (s.page || [])) {
      if (p.uuid === A.pageUuid) { sch = s; pg = p; break; }
    }
    if (pg) break;
  }
  if (!pg) throw new Error('按 pageUuid 找不到图页: ' + A.pageUuid + '（不按名称猜测）');
  if (A.schematicName && sch.name !== A.schematicName) {
    throw new Error('pageUuid 所属原理图 ' + sch.name + ' 与 schematicName ' + A.schematicName + ' 不一致');
  }
  if (A.pageName && pg.name !== A.pageName) {
    throw new Error('pageUuid 对应图页名 ' + pg.name + ' 与 pageName ' + A.pageName + ' 不一致');
  }
} else {
  sch = schs.find(s => s.name === A.schematicName);
  if (!sch) throw new Error('找不到原理图: ' + A.schematicName + '；可用=' + schs.map(s=>s.name).join(','));
  pg = (sch.page || []).find(p => p.name === A.pageName);
  if (!pg) throw new Error('原理图 ' + A.schematicName + ' 下找不到图页: ' + A.pageName
    + '；可用=' + (sch.page||[]).map(p=>p.name).join(','));
}
await openDoc(pg.uuid);
// 读之前先等屏障：否则读到的是上一次写入前的旧快照，会误判成「补丁没生效」
const preBarriers = await barriers(A.projectId);
// 任务书 06 R4 整改 1：projectId 必须来自**编辑器当前工程**，不能用请求参数 A.projectId
// 回填——否则上层缺身份时会把缓存/请求值当成"权威证据"。
let liveProject = null;
try { liveProject = await eda.dmt_Project.getCurrentProjectInfo(); } catch (e) { liveProject = null; }
const liveProjectId = (liveProject && (liveProject.uuid || liveProject.id)) || null;
const identity = { projectId: liveProjectId, requestedProjectId: A.projectId,
                   schematicName: sch.name, pageName: pg.name, pageUuid: pg.uuid };
const parts = (await eda.sch_PrimitiveComponent.getAll('part')) || [];
const flags = (await eda.sch_PrimitiveComponent.getAll('netflag')) || [];
const wires = (await eda.sch_PrimitiveWire.getAll()) || [];
const attrs = (await eda.sch_PrimitiveAttribute.getAll()) || [];

const components = [];
for (const p of parts) {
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
    // 完整属性表：Voltage Rating / Tolerance / Power 等降额审查必需的字段都在这里
    otherProperty: prop,
    uniqueId: p.uniqueId || null,
    pinCount: pins.length,
    pins,
  });
}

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
    nets, rows,
    topLevelKeys: Object.keys(parsed),
  };
} catch (e) {
  netlist = { error: 'JSON.parse 失败: ' + e.message, head: String(rawNetlist).slice(0, 200) };
}

return {
  identity,
  counts: { components: components.length, netFlags: flags.length,
            wires: wires.length, attributes: attrs.length },
  components,
  netFlags: flags.map(f => ({ primitiveId: f.primitiveId, name: f.name, x: f.x, y: f.y, rotation: f.rotation })),
  wires: wires.map(w => ({ primitiveId: w.primitiveId, net: w.net, line: w.line })),
  netLabels: attrs.filter(a => a.key === 'Net' || a.key === 'NET' || a.key === 'Net Label')
    .map(a => ({ primitiveId: a.primitiveId, key: a.key, value: a.value, x: a.x, y: a.y })),
  netlist,
  barriers: preBarriers,
};
"""


# ---------------------------------------------------------------- PCB 读取

PCB_READ = r"""
await openDoc(A.pcbUuid);
const comps = (await eda.pcb_PrimitiveComponent.getAll()) || [];
const pads = (await eda.pcb_PrimitivePad.getAll()) || [];
const lines = (await eda.pcb_PrimitiveLine.getAll()) || [];
const arcs = (await eda.pcb_PrimitiveArc.getAll()) || [];
const vias = (await eda.pcb_PrimitiveVia.getAll()) || [];
const nets = (await eda.pcb_Net.getAllNets()) || [];

// 板框：层 11 的 Polyline。findPrimitives 必须给至少一个过滤条件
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
  counts: { components: comps.length, pads: pads.length, lines: lines.length,
            arcs: arcs.length, vias: vias.length, nets: nets.length },
  components: comps.map(c => ({
    primitiveId: c.primitiveId, designator: c.designator,
    footprint: c.footprint ? c.footprint.name : null,
    layer: c.layer, x: c.x, y: c.y, rotation: c.rotation,
    padCount: (c.pads || []).length,
    pads: (c.pads || []).map(pp => ({ padNumber: pp.padNumber, net: pp.net || null })),
  })),
  pads: pads.map(p => ({
    primitiveId: p.primitiveId, padNumber: p.padNumber, net: p.net, layer: p.layer,
    x: p.x, y: p.y, rotation: p.rotation, shape: padShape(p.pad), hole: p.hole,
    designator: p.designator || null,
    componentId: p.componentId || p.parentComponentId || p.componentPrimitiveId || null,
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

# ---------------------------------------------------------------- 原理图写入

SCH_UPDATE_COMPONENT = r"""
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

SCH_MOVE_COMPONENT = r"""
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

SCH_ADD_COMPONENT = r"""
const identity = { projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName };
const found = await eda.lib_Device.search(A.keyword, undefined, undefined, undefined, A.itemsOfPage || 5, 1);
if (!Array.isArray(found) || !found.length) throw new Error('库搜索无结果: ' + A.keyword);
const dev = found[0];
const res = must(await eda.sch_SourcePrimitiveComponent.add({
  ...identity, libraryUuid: dev.libraryUuid, name: dev.name,
  x: A.x, y: A.y, designator: A.designator || undefined, properties: A.properties || undefined,
}), 'add');
const geom = must(await eda.sch_SourcePin.getGeometry({ ...identity, primitiveId: res.primitiveId }), 'getGeometry');
return {
  library: { name: dev.name, libraryUuid: dev.libraryUuid,
             footprint: dev.footprint, supplierId: dev.supplierId },
  primitiveId: res.primitiveId, designator: res.designator,
  pins: (geom || []).map(g => ({ pinId: g.pinId, pinNumber: g.pinNumber, pinName: g.pinName,
                                 x: g.x, y: g.y, side: g.side })),
  barriers: await barriers(A.projectId),
};
"""

SCH_ADD_WIRE = r"""
const identity = { projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName };
const res = must(await eda.sch_SourcePrimitiveWire.add({ ...identity, line: A.line, net: A.net }), 'addWire');
return { primitiveId: res.primitiveId, net: res.net, line: A.line, barriers: await barriers(A.projectId) };
"""

SCH_ADD_NET_LABEL = r"""
const identity = { projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName };
const res = must(await eda.sch_SourcePrimitiveAttribute.addNetLabel({
  ...identity, net: A.net, x: A.x, y: A.y, rotation: A.rotation || 0,
}), 'addNetLabel');
return { primitiveId: res.primitiveId, net: res.net, barriers: await barriers(A.projectId) };
"""

SCH_ADD_NET_FLAG = r"""
// 字段名是 type，不是 netFlagType（实测传 netFlagType 报「不支持的网络符号类型: undefined」）
const identity = { projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName };
const res = must(await eda.sch_SourcePrimitiveComponent.addNetFlag({
  ...identity, type: A.type, net: A.net, x: A.x, y: A.y, rotation: A.rotation || 0,
}), 'addNetFlag');
return { primitiveId: res.primitiveId, type: A.type, net: A.net, barriers: await barriers(A.projectId) };
"""

SCH_REMOVE = r"""
// 删除顺序严格为：标签/符号 -> 导线 -> 器件。
// 器件 withWires=true 会连带删导线，之后再去删那些导线会撞 PRIMITIVE_NOT_FOUND，故按幂等处理。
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


# ---------------------------------------------------------------- 规则检查

ERC = r"""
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

DRC = r"""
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


# ---------------------------------------------------------------- PCB 写入

PCB_ADD_COMPONENT = r"""
await openDoc(A.pcbUuid);
const found = await eda.lib_Device.search(A.keyword, undefined, undefined, undefined, 5, 1);
if (!Array.isArray(found) || !found.length) throw new Error('库搜索无结果: ' + A.keyword);
const dev = found[0];
let comp = await eda.pcb_PrimitiveComponent.create(dev, A.layer, A.x, A.y, A.rotation || 0);
if (!comp) throw new Error('pcb_PrimitiveComponent.create 返回空');
// 位号是自动分配的（R1/R2/R3...），需要固定位号必须再 modify 一次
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
  pads: mine.map(p => ({ primitiveId: p.primitiveId, padNumber: p.padNumber,
                         net: p.net, x: p.x, y: p.y, layer: p.layer })),
  barriers: await barriers(A.projectId),
};
"""

PCB_DELETE_COMPONENT = r"""
await openDoc(A.pcbUuid);
await eda.pcb_PrimitiveComponent.delete(A.primitiveId);
return { deleted: A.primitiveId, barriers: await barriers(A.projectId) };
"""

PCB_MOVE_COMPONENT = r"""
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

PCB_MOVE_SILK = r"""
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

FIND_SILK = r"""
await openDoc(A.pcbUuid);
const attrs = (await eda.pcb_PrimitiveAttribute.getAll()) || [];
const hits = attrs.filter(a => a.value === A.designator && (a.key === 'Designator' || a.key === 'Reference'));
if (!hits.length) throw new Error('未找到位号丝印: ' + A.designator);
const a = hits[0];
return { primitiveId: a.primitiveId, key: a.key, value: a.value, x: a.x, y: a.y,
         parentPrimitiveId: a.parentPrimitiveId };
"""

PCB_CREATE_TRACK = r"""
// 必须用位置参数：doc api 写的是对象，运行时签名是 create(net, layer, sx, sy, ex, ey, width)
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

PCB_MODIFY_TRACK = r"""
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

PCB_DELETE_TRACKS = r"""
await openDoc(A.pcbUuid);
let ids = A.primitiveIds || [];
if ((!ids || !ids.length) && A.cleanupNet) {
  const all = (await eda.pcb_PrimitiveLine.getAll()) || [];
  ids = all.filter(l => l.net === A.cleanupNet).map(l => l.primitiveId);
}
let removed = 0;
if (ids.length) { await eda.pcb_PrimitiveLine.delete(ids); removed = ids.length; }
return { removed, ids, barriers: await barriers(A.projectId) };
"""

PCB_IMPORT_CHANGES = r"""
await openDoc(A.pcbUuid);
const ok = await eda.pcb_Document.importChanges(undefined, true);
return { ok, barriers: await barriers(A.projectId) };
"""


# ---------------------------------------------------------------- 库与快照

LIB_SEARCH_DEVICE = r"""
const found = await eda.lib_Device.search(A.keyword, undefined, undefined, undefined, A.itemsOfPage || 10, 1);
if (!Array.isArray(found)) throw new Error('lib_Device.search 返回非数组');
return found.map(d => ({
  name: d.name, libraryUuid: d.libraryUuid, supplierId: d.supplierId,
  manufacturerPart: d.manufacturerId, description: d.description,
  symbol: d.symbol, footprint: d.footprint,
  otherProperty: d.otherProperty,
}));
"""

# 快照：记录当前原理图全部图元 ID，用于补丁失败时精确回滚
SCH_SNAPSHOT = r"""
await openDoc(A.pageUuid);
const parts = (await eda.sch_PrimitiveComponent.getAll('part')) || [];
const flags = (await eda.sch_PrimitiveComponent.getAll('netflag')) || [];
const wires = (await eda.sch_PrimitiveWire.getAll()) || [];
const attrs = (await eda.sch_PrimitiveAttribute.getAll()) || [];
return {
  takenAt: Date.now(),
  components: parts.map(p => ({ id: p.primitiveId, designator: p.designator })),
  netFlags: flags.map(f => ({ id: f.primitiveId, name: f.name })),
  wires: wires.map(w => ({ id: w.primitiveId, net: w.net, line: w.line })),
  attributes: attrs.map(a => ({ id: a.primitiveId, key: a.key, value: a.value })),
};
"""

# ---------------------------------------------------------------- 引脚定位

PIN_GEOMETRY = r"""
// 引脚坐标红线的唯一实现：只信 getGeometry，绝不自行推算。
// 网表才是「引脚 -> 网络」的权威来源（画布引脚对象不带 net 字段）。
const identity = { projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName };

// 1) 先确定这个 primitiveId 对应哪个位号（一次 getAll，不在循环里重复取）
const parts = (await eda.sch_PrimitiveComponent.getAll('part')) || [];
const me = parts.find(p => p.primitiveId === A.primitiveId);
const designator = (me && me.designator) || A.designator || null;

// 2) 几何：唯一可信来源
const g = must(await eda.sch_SourcePin.getGeometry({ ...identity, primitiveId: A.primitiveId }), 'getGeometry');
// 编号与名称都可定位：模型天然用 VOUT/VDD 这类引脚名指代，工具只认编号会误伤
const want = String(A.pinNumber).trim().toLowerCase();
const hit = (g || []).find(x => String(x.pinNumber).toLowerCase() === want
  || String(x.pinName || '').trim().toLowerCase() === want);
if (!hit) {
  throw new Error('器件 ' + (designator || A.primitiveId) + ' 上找不到引脚 ' + A.pinNumber
    + '；可用引脚=' + (g || []).map(x => x.pinNumber).join(','));
}

// 3) 网络：从网表按 (位号, 引脚号) 精确查
let net = null;
try {
  const parsed = JSON.parse(await eda.sch_Netlist.getNetlist());
  for (const c of Object.values(parsed.components || {})) {
    const des = c.designator || (c.props || {}).Designator;
    if (designator && des !== designator) continue;
    const info = (c.pinInfoMap || {})[String(hit.pinNumber)];
    if (info) { net = info.net || null; break; }
  }
} catch (e) { /* 网表取不到就不带 net，不阻断几何解析 */ }

return {
  designator,
  primitiveId: A.primitiveId,
  pinNumber: hit.pinNumber,
  pinName: hit.pinName,
  x: hit.x, y: hit.y,
  side: hit.side, length: hit.length,
  direction: hit.direction,
  bodyBBox: hit.bodyBBox,
  net,
};
"""

FIND_COMPONENT = r"""
await openDoc(A.pageUuid);
const parts = (await eda.sch_PrimitiveComponent.getAll('part')) || [];
const hit = parts.filter(p => p.designator === A.designator);
return hit.map(p => ({
  primitiveId: p.primitiveId,
  designator: p.designator,
  x: p.x, y: p.y, rotation: p.rotation,
  componentName: (p.component || {}).name,
  footprint: p.footprint ? p.footprint.name : null,
  value: (p.otherProperty || {}).Value || null,
}));
"""

# ---------------------------------------------------------------- 预清理

CLEANUP_PROBE = r"""
// 清理上一次探测遗留的图元。两条判据：位号前缀（可多个）+ 网络名前缀。
// 删除顺序严格为：网络标签 -> 网络符号 -> 导线 -> 器件。
await openDoc(A.pageUuid);
const identity = { projectId: A.projectId, schematicName: A.schematicName, pageName: A.pageName };
const out = { components: [], wires: 0, netLabels: 0, netFlags: 0 };
// 支持单前缀或多前缀：探测位号统一用 R9xx / C9xx / U9xx 号段
const prefixes = Array.isArray(A.designatorPrefixes) ? A.designatorPrefixes
  : [A.designatorPrefix || 'R9'];
const np = A.netPrefix || 'AGENT_';
const matchDesignator = (d) => prefixes.some(p => String(d || '').startsWith(p));

const attrs = (await eda.sch_PrimitiveAttribute.getAll()) || [];
const badLabels = attrs.filter(a => (a.key === 'Net' || a.key === 'NET')
  && String(a.value || '').startsWith(np));
for (const a of badLabels) {
  const r = await eda.sch_SourcePrimitiveAttribute.removeNetLabel({ ...identity, primitiveId: a.primitiveId });
  if (r && r.ok) out.netLabels++;
}

const flags = (await eda.sch_PrimitiveComponent.getAll('netflag')) || [];
const badFlags = flags.filter(f => String(f.name || '').startsWith(np));
for (const f of badFlags) {
  const r = await eda.sch_SourcePrimitiveComponent.removeNetFlag({ ...identity, primitiveId: f.primitiveId });
  if (r && r.ok) out.netFlags++;
}

const wires = (await eda.sch_PrimitiveWire.getAll()) || [];
const badWires = wires.filter(w => String(w.net || '').startsWith(np));
for (const w of badWires) {
  const r = await eda.sch_SourcePrimitiveWire.remove({ ...identity, primitiveId: w.primitiveId });
  if (r && r.ok) out.wires++;
}

const parts = (await eda.sch_PrimitiveComponent.getAll('part')) || [];
const badParts = parts.filter(p => matchDesignator(p.designator));
for (const p of badParts) {
  const r = await eda.sch_SourcePrimitiveComponent.remove({
    ...identity, primitiveId: p.primitiveId, withWires: true });
  if (r && r.ok) out.components.push(p.designator);
}

out.barriers = await barriers(A.projectId);
return out;
"""

# ---------------------------------------------------------------- 多 Board 探测

COUNT_PARTS_PER_PAGE = r"""
// 多 Board 工程里，逐个图页统计器件数，供 boot 选「器件最多的那个」。
// 必须等 waitForDocumentReady：否则切页后 getAll('part') 读到的还是上一个文档。
const out = {};
for (const s of A.schematics || []) {
  let total = 0;
  for (const p of s.pages || []) {
    try {
      const tab = await eda.dmt_EditorControl.openDocument(p.uuid);
      if (tab) {
        await eda.dmt_EditorControl.waitForDocumentReady(tab, 30000);
      }
      await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 30000 });
      const parts = await eda.sch_PrimitiveComponent.getAll('part');
      total += Array.isArray(parts) ? parts.length : 0;
    } catch (e) { /* 单页失败不影响整体统计 */ }
  }
  out[s.name] = total;
}
return out;
"""
