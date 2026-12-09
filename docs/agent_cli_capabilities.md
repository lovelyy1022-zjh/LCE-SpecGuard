# Agent 驱动 API 能力手册

> 面向 **AI Agent 赛道**：把嘉立创EDA专业版的「读 → 改 → 验」闭环沉淀成**确定性工具底座**，
> 供任意大模型的 System Prompt 与 Tool Definition 直接引用。
>
> 探测脚本：`scripts/probe_agent_loop.py`
> 实测日期：2026-12-09
> 客户端：嘉立创EDA专业版 `JLCEDA Pro 4.1.126.e878aa07`（编辑器运行时 `4.1.126`，`isClient=true`）
> 桥接：`connected=true`、`versionMatch=true`；运行模式 `HALF_OFFLINE`
> 实测工程：`sandbox_demo`（闭环写读验）+ `555呼吸灯板`（真实板读取，31 器件 / 109 焊盘 / 307 走线 / 15 过孔 / 25 网络）
> 原始报告：`logs/agent_loop/<时间戳>/report.json`

---

## 0. 一页结论

| 能力 | 结论 | 关键 API |
| --- | --- | --- |
| 原理图读取（器件/引脚/网表） | ✅ 完整可用 | `sch_PrimitiveComponent.getAll` + `sch_SourcePin.getGeometry` + `sch_Netlist.getNetlist` |
| PCB 读取（器件/焊盘/走线/过孔/板框） | ✅ 完整可用 | `pcb_PrimitiveComponent/Pad/Line/Via.getAll` + `pcb_Primitive.findPrimitives({layers:[11]})` |
| 原理图修改（改参数/放器件/加导线/加网络标签） | ✅ 完整可用，异步写入 | `sch_SourcePrimitiveComponent.add/update` + `sch_SourcePrimitiveWire.add` + `sch_SourcePrimitiveAttribute.addNetLabel` |
| 原理图网络符号（电源/地） | ✅ 可用，**字段名是 `type`** | `sch_SourcePrimitiveComponent.addNetFlag` |
| PCB 修改（放器件/移器件/移丝印/建走线/改线宽） | ✅ 可用（beta） | `pcb_PrimitiveComponent.create/modify` + `pcb_PrimitiveLine.create/modify/delete` + `pcb_PrimitiveAttribute.modify` |
| 原理图 ERC | ✅ 可用，**但只有画布 API** | `sch_Drc.check(strict, ui, verbose)` |
| PCB DRC | ✅ 可用，返回结构化明细 | `pcb_Drc.check` + `pcb_Drc.checkDetailed({includeGroups})` |
| 闭环复验（改 → DRC 变红 → 回滚 → 变绿） | ✅ **已实测打通** | 见 §5 |
| 原理图 Source 层 ERC | ❌ `sch_SourceDrc.check` 尚未实现 | — |
| PCB 侧 Source API | ❌ 运行时全部 `undefined` | 只能用画布 API |

**一句话**：原理图有异步 Source 快路径（无需打开图页），PCB 只能走画布 API（必须开文档 + 等屏障）；
两者都能被 CLI `invoke` 确定性驱动，**读 → 改 → 验** 闭环成立。

---

## 1. 调用模型：一次 invoke 就是一次工具调用

所有能力都收敛到一个传输层：

```bash
lceda-pro invoke --session <session-id> --code-file <op.js> --args '<JSON>' --timeout <ms>
```

| 约定 | 说明 |
| --- | --- |
| 代码形态 | `--code-file` 里是**异步函数体**，可直接 `await` / `return` |
| 参数 | `--args` 必须是 JSON **对象**，代码里用 `__CLI__.args` 读取 |
| 返回 | `return` 的值被 JSON 序列化后放进信封的 `value` |
| 成败判定 | **信封 `ok:true` 只代表 JS 跑完了**；业务成败必须在 JS 里显式 `throw` |
| 大小限制 | `--code` 受 Windows 命令行约 32 KB 限制，**大段代码一律用 `--code-file`** |
| 超时 | `--timeout` 到期只放弃等待，**不会中断代码**；检查 `error.cause.executionState` |

标准前置片段（本手册所有模板都以此开头）：

```javascript
const A = __CLI__.args || {};
const must = (r, what) => {
  if (!r || r.ok !== true) {
    const e = (r && r.error) || {};
    throw new Error(what + ' 失败: ' + (e.code || '?') + ' - ' + (e.message || '?'));
  }
  return r.value;
};
```

---

## 2. 等待屏障（红线：严禁固定 sleep 替代）

### 2.1 两道屏障

```javascript
const barriers = async (projectId) => {
  // 屏障一：落盘（.eprj3 文件夹工程才有意义；云端工程返回 notApplicable）
  const p = await eda.sch_SourceDocument.waitForPersistReady({ projectId });
  // 屏障二：画布 / 读模型刷新（网表、DRC、区域查询都依赖它）
  const c = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
  return { persist: p && p.ok ? p.value : { ok: false, error: p && p.error },
           consistent: c ? { ok: c.ok, timeout: c.timeout } : null };
};
```

| 依赖什么 | 调哪个屏障 | 实测 |
| --- | --- | --- |
| 磁盘文件是否最新（交接、另进程读） | `sch_SourceDocument.waitForPersistReady` | `waitedMs` 0–1065 ms，`pendingDocs:[]` |
| 网表 / DRC / 区域查询是否已反映改动 | `sch_Document.waitForAllDocsConsistent` | 返回 `{ok:true, timeout:false}`，耗时 7–175 ms |
| 工程刚 `open` 完 | 轮询 `getReadyState()` + `getAllPcbsInfo()` + `getAllSchematicsInfo()` | 见 §2.2 |
| 画布文档是否加载完 | `dmt_EditorControl.waitForDocumentReady(tabId)` | 通常已就绪，0–1 ms |

### 2.2 一个必须知道的坑：open 之后不能用 `while` 空转轮询

`dmt_Project.waitForReady(undefined)` 在无头会话里会**在工程尚未加载时立即返回**，
随后 `getCurrentProjectInfo()` 是 `undefined`，直接取 `.uuid` 就炸。

更隐蔽的是：**紧循环轮询会把工程加载任务饿死**。实测在同一个 invoke 里
用 `while (Date.now() < deadline)` 不做任何让出、连续 `await` 轻量查询，
90 秒后 `getCurrentProjectInfo()` **依然是 `undefined`**；
而每隔 400 ms 让出一次宏任务，3.6–4.9 秒就就绪。

正确写法（这里的 sleep 只是**轮询间隔**，退出条件由就绪状态决定，不是靠睡固定时长）：

```javascript
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const deadline = Date.now() + 90000;
let project = null, pcbs = [], schematics = [];
while (Date.now() < deadline) {
  try { project = await eda.dmt_Project.getCurrentProjectInfo(); } catch (e) {}
  try { pcbs = (await eda.dmt_Pcb.getAllPcbsInfo()) || []; } catch (e) {}
  try { schematics = (await eda.dmt_Schematic.getAllSchematicsInfo()) || []; } catch (e) {}
  if (project && pcbs.length && schematics.length) break;
  await sleep(400);          // 必须让出宏任务队列
}
if (!project) throw new Error('工程未就绪');
```

实测就绪时间线：`4 ms: notLoaded → 2 s: loading → 3.3 s: ready + 有工程`。

---

## 3. 读取（Read）

### 3.1 定位：工程 / 原理图 / 图页 / PCB

```javascript
const project = await eda.dmt_Project.getCurrentProjectInfo();   // {uuid, name}
const schs = await eda.dmt_Schematic.getAllSchematicsInfo();      // [{uuid, name, page:[{uuid,name}]}]
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();                  // [{uuid, name}]
const identity = {
  projectId: project.uuid,
  schematicName: schs[0].name,   // 工程内唯一
  pageName: schs[0].page[0].name // 其原理图内唯一
};
```

Source API **不需要打开图页**；画布 API（`sch_Primitive*` / `pcb_Primitive*` / `*_Drc`）
必须先 `dmt_EditorControl.openDocument(uuid)` 并等 `waitForDocumentReady`。

### 3.2 原理图器件（含型号 / LCSC / 引脚真实坐标）

```javascript
const parts = await eda.sch_PrimitiveComponent.getAll('part');   // 只需 'part'；还有 netflag/netport/...
const components = [];
for (const p of parts) {
  const prop = p.otherProperty || {};
  // 引脚坐标红线：只信 getGeometry，绝不自行推算
  const g = await eda.sch_SourcePin.getGeometry({ ...identity, primitiveId: p.primitiveId });
  components.push({
    primitiveId: p.primitiveId,
    designator: p.designator,                 // 位号
    componentName: p.component.name,          // 器件名（库内名）
    footprint: p.footprint ? p.footprint.name : prop.Footprint,
    value: prop.Value,                        // 阻值 / 容值
    lcsc: prop['Supplier Part'],              // LCSC 编号，如 C23186
    manufacturerPart: prop['Manufacturer Part'],
    x: p.x, y: p.y, rotation: p.rotation, mirror: p.mirror,
    pins: (g.ok ? g.value : []).map(x => ({
      pinNumber: x.pinNumber, pinName: x.pinName,
      x: x.x, y: x.y, side: x.side, length: x.length,
      direction: x.direction, bodyBBox: x.bodyBBox
    }))
  });
}
```

实测样本（`555呼吸灯板` 的 J1，Type-C 母座，16 脚）：

```json
{ "designator": "J1", "componentName": "TYPE-C-31-M-12",
  "footprint": "USB-C_SMD-TYPE-C-31-M-12_1",
  "x": 110, "y": 650, "rotation": 0, "pinCount": 16,
  "pins": [
    { "pinId": "83d79e63c028ca6e-e4", "pinNumber": "A1B12", "pinName": "GND",
      "x": 75, "y": 705, "side": "left", "length": 10,
      "bodyBBox": { "minX": 85, "minY": 585, "maxX": 135, "maxY": 715 } },
    { "pinId": "83d79e63c028ca6e-e8", "pinNumber": "A4B9", "pinName": "VBUS",
      "x": 75, "y": 695, "side": "left", "length": 10, "bodyBBox": { ... } }
  ] }
```

> `getGeometry` 返回的 `x/y` **已经是应用旋转与镜像后的绝对连接点坐标**，
> `bodyBBox` 也是应用变换后的本体包围盒。**不要再用器件坐标 + 封装相对坐标自己转一遍**，会重复旋转。

### 3.3 原理图网表（Ground Truth）

```javascript
const raw = await eda.sch_Netlist.getNetlist();          // 默认 JLCEDA，返回 JSON 字符串
const parsed = JSON.parse(raw);
// 关键：连接关系在 components[uid].pinInfoMap，**没有顶层 nets 字段**
const rows = [], nets = {};
for (const [uid, c] of Object.entries(parsed.components || {})) {
  const designator = c.designator || c.props.Designator;
  for (const [pinNumber, pin] of Object.entries(c.pinInfoMap || {})) {
    rows.push({ designator, pinNumber, pinName: pin.name, net: pin.net });
    if (pin.net) (nets[pin.net] = nets[pin.net] || []).push({ designator, pinNumber });
  }
}
```

实测（`555呼吸灯板`）：**31 器件 / 109 引脚行 / 25 网络**，与 `pcb_PrimitivePad.getAll()` 的 109 个焊盘逐一对上。
顶层键固定为：`version / projectId / components / designRule / differentialPair / netClass / equalLengthNetGroup / differentialPairs`。

网络名实测：`GND, VBUS, CC1, CC2, PROG, VBAT, STDBY_N, CHRG_N, LEDC_A, LEDS_A, BATN, VDD_DW, OD, CSI_N, OC, MID, VCC, LFO_T, CONT1, LFO_D, PWM_T, CONT2, PWM_D, LED_K, LED_A`。

### 3.4 PCB 读取

```javascript
const comps = await eda.pcb_PrimitiveComponent.getAll();   // 位号 / 封装 / 层 / 坐标 / 旋转角
const pads  = await eda.pcb_PrimitivePad.getAll();         // 编号 / 网络 / 坐标 / 形状 / 孔
const lines = await eda.pcb_PrimitiveLine.getAll();        // 走线
const arcs  = await eda.pcb_PrimitiveArc.getAll();         // 圆弧走线
const vias  = await eda.pcb_PrimitiveVia.getAll();         // 过孔
const nets  = await eda.pcb_Net.getAllNets();              // 网络清单

// 板框：层 11 的 Polyline（findPrimitives 必须给至少一个过滤条件）
const outline = await eda.pcb_Primitive.findPrimitives({ layers: [11], locked: false, limit: 200 });
const bbox = await eda.pcb_Primitive.getPrimitivesBBox(outline.items.map(i => i.primitiveId));
const poly = await eda.pcb_PrimitivePolyline.get(outline.items[0].primitiveId); // {polygon:{polygon:[...]}}
```

实测样本：

```json
器件: { "designator": "C1", "footprint": "C0603", "layer": 1, "x": 820, "y": 570, "rotation": 0, "padCount": 2 }
焊盘: { "padNumber": "2", "net": "GND", "layer": 1, "x": 847.6, "y": 570, "rotation": 0,
        "shape": "RECT", "hole": null }
走线: { "net": "LED_K", "layer": 1, "startX": 1008.8074, "startY": 287.3993,
        "endX": 1041.6174, "endY": 287.3993, "lineWidth": 10 }
过孔: { "net": "CC2", "x": 313.1392, "y": 1159.9971, "diameter": 24, "holeDiameter": 12, "viaType": 0 }
板框: { "count": 1, "bbox": { "minX": -5, "minY": -5, "maxX": 1974, "maxY": 1580 },
        "polygon": { "polygon": [0,0,"L",0,1575,1969,1575,1969,0,0,0] } }
```

- **单位是 mil，且是数据原点**（与画布坐标不同，必要时用 `pcb_Document.convertCanvasOriginToDataOrigin`）。
- 焊盘 `x/y` **已是应用器件旋转后的绝对坐标**；器件旋转角在 `component.rotation`。
- `getState_Pad` 形状编码：`['RECT',w,h,r]` / `['OVAL',w,h]` / `['ELLIPSE',w,h]` / `['POLYGON',[...]]`。

---

## 4. 修改（Act）

### 4.1 原理图：改参数（阻值 / 容值）

```javascript
const res = must(await eda.sch_SourcePrimitiveComponent.update({
  projectId, schematicName, pageName,
  primitiveId: 'e0f0af7e11a86e37',
  properties: { Value: '9.9k' }
}), 'update');
const after = must(await eda.sch_SourcePrimitiveComponent.get({ projectId, schematicName, pageName,
  primitiveId: 'e0f0af7e11a86e37' }), 'get');
await barriers(projectId);   // 写后必等屏障
```

实测：`Value: 5.1k → 9.9k`，回读一致；`get` 返回 `{primitiveId, designator, x, y, rotation, mirror, subPartName, properties, pins}`。

> **保留键会被整次拒绝**：`Symbol` / `SymbolName` / `Device` / `DeviceName` / `Footprint` / `FootprintName` / `Unique ID`
> 出现在 `properties` 里直接报 `PARAM_INVALID`，实测报错原文：
> 「Symbol 由内部维护（描述器件与符号 / 封装 / 器件库的绑定关系），不允许通过 properties 写入」。

### 4.2 原理图：放置器件

```javascript
// 1) 系统库搜索（模糊搜索；精确检索用 lib_Device.searchByProperties）
const found = await eda.lib_Device.search('0603WAF5101T5E', undefined, undefined, undefined, 5, 1);
const dev = found[0];   // {uuid, libraryUuid, name, symbol, footprint, supplierId, ...}

// 2) Source 放置
const res = must(await eda.sch_SourcePrimitiveComponent.add({
  projectId, schematicName, pageName,
  libraryUuid: dev.libraryUuid, name: dev.name,
  x: 600, y: 400, designator: 'R901',
  properties: { Value: '5.1k' }
}), 'add');

// 3) 立刻取真实引脚坐标（后续连线全靠它）
const pins = must(await eda.sch_SourcePin.getGeometry({ projectId, schematicName, pageName,
  primitiveId: res.primitiveId }), 'getGeometry');
```

实测：放置 R901 于 `(600,400)`，`getGeometry` 返回 `pin1=(580,400) side=left`、`pin2=(620,400) side=right`。
**`x/y` 是器件锚点，不等于外形中心，也不含引脚长度**——这正是必须先 `getGeometry` 的原因。

### 4.3 原理图：加导线 / 网络标签 / 网络符号

```javascript
// 导线：端点必须与引脚连接点坐标完全一致才会连通（接口不吸附）
const w = must(await eda.sch_SourcePrimitiveWire.add({
  projectId, schematicName, pageName,
  line: [[580, 400], [540, 400]],   // 相邻点必须水平或垂直
  net: 'AGENT_GND'
}), 'addWire');

// 网络标签
const nl = must(await eda.sch_SourcePrimitiveAttribute.addNetLabel({
  projectId, schematicName, pageName, net: 'AGENT_GND', x: 540, y: 400, rotation: 0
}), 'addNetLabel');

// 网络符号（电源 / 地）——字段名是 type，不是 netFlagType
const flag = must(await eda.sch_SourcePrimitiveComponent.addNetFlag({
  projectId, schematicName, pageName,
  type: 'Power',        // Power | Ground | AnalogGround | ProtectGround
  net: 'VCC', x: 620, y: 400, rotation: 270
}), 'addNetFlag');
```

实测闭环：放置 R901 → 两根引线（接 pin1/pin2）→ 网络标签 `AGENT_GND` →
等屏障 → 回读网表得到 `{'1': 'AGENT_GND', '2': 'AGENT_VCC'}`。

**方向约定**（实测踩过）：`rotation=0` 时电源符号朝上（引脚在下）、地符号朝下（引脚在上）；
把符号贴在引脚正上方会触发 `OVERLAPPIN` fatalError。正确做法是**先画一段引线，再把符号放到引线末端**。

### 4.4 PCB：放置 / 移动器件、移动丝印

```javascript
// 放置（画布 API，beta）：器件对象直接来自库搜索结果
let comp = await eda.pcb_PrimitiveComponent.create(dev, 1, 300, 300, 0);
// 位号是自动分配的（R1/R2/R3...），需要固定位号必须再 modify 一次
comp = await eda.pcb_PrimitiveComponent.modify(comp.primitiveId, { designator: 'R901' });

// 移动 / 旋转
await eda.pcb_PrimitiveComponent.modify(comp.primitiveId, { x: 360, y: 300, rotation: 90 });

// 移动丝印：位号是一个 Attribute 图元，parentPrimitiveId 指向器件
const attrs = await eda.pcb_PrimitiveAttribute.getAll();
const silk = attrs.find(a => a.key === 'Designator' && a.value === 'R901');
await eda.pcb_PrimitiveAttribute.modify(silk.primitiveId, { x: silk.x + 30, y: silk.y + 20 });
```

实测：放置 R901 @ `(300,300)`，焊盘落在 `(270.3,300)` 与 `(329.7,300)`；
移动后 `(360,300)`；丝印 `(302.469,334.008) → (332.469,354.008)`，回读一致。

### 4.5 PCB：建走线 / 改线宽

```javascript
// 必须用**位置参数**：create(net, layer, startX, startY, endX, endY, lineWidth)
const line = await eda.pcb_PrimitiveLine.create('AGENT_PROBE', 1, 150, 200, 250, 200, 10);

// 改线宽
const m = await eda.pcb_PrimitiveLine.modify(line.primitiveId, { lineWidth: 20 });
// 改完再读一次确认
const after = await eda.pcb_PrimitiveLine.get(line.primitiveId);   // lineWidth: 20

// 删除（按 ID 或按网络清理）
await eda.pcb_PrimitiveLine.delete([line.primitiveId]);
```

> **这是一个真实的签名陷阱**：`doc api` 把 `PCB_PrimitiveLine.create` 列成一个 `params` 对象，
> 但运行时签名是 `async create(t,n,i,r,s,o,a,l)`（8 个位置参数）。
> 传对象会报「**错误：无法创建直线图元，坐标必须是有限数值。**」——错误信息完全不提参数形状，
> 只有对照运行时函数源码才能定位。**结论：PCB 画布 API 一律按位置参数调用。**

---

## 5. 复验（Verify）——闭环的核心

### 5.1 原理图 ERC

```javascript
await openDoc(pageUuid);                                  // 画布 API，必须先开文档
const detail = await eda.sch_Drc.check(true, false, true);  // (strict, userInterface, includeVerboseError)
const gate   = await eda.sch_Drc.check(true, false, false); // 只要布尔门禁
```

`includeVerboseError=true` 时返回**数组**，每条结构：

```json
{ "type": "warn",                    // fatalError | error | warn
  "rule": "CHECKFLOATPIN",           // OBJECTOUTSIDESHEET / ATTRMATCHCODE / CHECKFLOATPIN / OVERLAPPIN / ...
  "primitives": [ { "primitiveId": "bbeec0027038451e-e20", "sheet": "15c7b9e21bf0ad55",
                    "designator": "SW1", "name": "3" } ] }
```

> **`strict=true` 时 warning 也会让门禁为 `false`**。实测 `555呼吸灯板` 基线：
> 门禁 `false`，但明细里**只有 3 条 warn、0 条 error**（`OBJECTOUTSIDESHEET` / `ATTRMATCHCODE` / `CHECKFLOATPIN`）。
> 只关心 error 的 Agent 必须以明细过滤结果为准，**不要直接信布尔值**。

### 5.2 PCB DRC

```javascript
await openDoc(pcbUuid);
const gate = await eda.pcb_Drc.check(true, false, false);            // 非交互门禁
const d = await eda.pcb_Drc.checkDetailed({ includeGroups: true });  // 结构化明细
```

```json
{ "state": "failed", "totalCount": 2, "failedItems": 0,
  "groups": [ { "name": "Connection Error", "count": 1 }, { "name": "Netlist Error", "count": 1 } ],
  "violations": [
    { "ruleName": "copperThickness1oz", "errorType": "Safe Spacing", "layerIds": [1],
      "position": { "x": 200, "y": 400 },
      "obj1": "cbd07591403de361", "obj1Type": "Track",
      "obj2": "c8d2dd491e040ecc", "obj2Type": "Track",
      "explanation": "copperThickness1oz", "minDistance": 0, "clearance": 0.40157 },
    { "ruleName": "Import Changes", "errorType": "Netlist Error",
      "obj1Type": "Schematic Netlist", "obj2Type": "PCB Netlist",
      "explanation": "PCB and schematic netlist does not match." } ] }
```

**8 个固定分组名**：`Clearance Error` / `Clearance Error in the same footprint` / `Physical Error` / `Differential Pair Error` / `Connection Error` / `Netlist Error` / `Panel Interference` / `Creepage Error`。

### 5.3 闭环实测记录（sandbox_demo）

| 阶段 | DRC | ERC | 说明 |
| --- | --- | --- | --- |
| 基线（空板） | `passed`，0 违规 | 门禁 `true`，0 条 | 干净起点 |
| 改后（放器件 + 建走线 + 改线宽） | `failed`，2 违规：`Connection Error`×1 + `Netlist Error`×1 | 门禁 `false`，3 条（全 warn） | 原理图与 PCB 不一致，DRC 抓到 |
| 回滚后（删除全部探测写入） | `passed`，0 违规 | 门禁 `true`，0 条 | **回到基线，证明改动可逆** |

> `Netlist Error` 的消除方式：`await eda.pcb_Document.importChanges(undefined, true)`
> （`force=true` 跳过弹窗并等待导入完成），实测返回 `true` 后 DRC 立即回到 `passed`。

---

## 6. 实测发现的限制清单（全部为实测证伪，非"没试过"）

| # | 能力 | 实测现象 | 应对 |
| --- | --- | --- | --- |
| 1 | `sch_SourceDrc.check` | 抛「**SCH_SourceDrc.check 尚未实现**」（运行时存在但空实现） | 改用画布 `sch_Drc.check`，先 `openDocument` |
| 2 | `sch_SourceNet.getConnections` | 「尚未实现」 | 用 `sch_Netlist.getNetlist` 取网表 |
| 3 | `sch_SourceNetlist.getNetlistInRegion` | 「尚未实现」 | 取全量网表后本地过滤 |
| 4 | `sch_Net.getAllNets` / `getAllNetsName` / `getCurrentProjectAllNets` | 均返回 `[]`（alpha，空实现） | 用网表的 `pinInfoMap` 自行聚网络 |
| 5 | PCB 侧 Source API（`pcb_SourceDocument` / `pcb_SourcePrimitivePad/Track/Via` / `pcb_SourceNet`） | 运行时全部 `undefined` | PCB 只能走画布 API + 文档屏障 |
| 6 | `pcb_SourceDocument.waitForPersistReady` | 不存在 | PCB 落盘屏障只能借 `sch_SourceDocument.waitForPersistReady({projectId})`（实测对 PCB 同样生效） |
| 7 | `PCB_PrimitiveLine.create` 的参数形状 | `doc api` 写的是对象，运行时是 8 个位置参数；传对象报「坐标必须是有限数值」 | **一律位置参数** |
| 8 | `PCB_PrimitiveLine.create(lineWidth<=0)` | 抛「线宽必须大于 0（收到 0）」 | 线宽必须 > 0，省略则用当前层默认值 |
| 9 | `PCB_PrimitiveLine.create` 板外坐标 | **不校验边界**，板外照样创建成功 | Agent 必须自己按板框 bbox 做范围校验 |
| 10 | `sch_SourcePrimitiveComponent.addNetFlag` 字段名 | 传 `netFlagType` 报「不支持的网络符号类型: undefined」 | 字段名是 `type` |
| 11 | `sch_SourcePrimitiveComponent.update` 保留键 | 传 `Symbol` 等报 `PARAM_INVALID` | 只写业务属性（Value/Tolerance/...） |
| 12 | `sch_SourcePrimitiveComponent.remove(withWires:true)` | 会连带删掉导线；之后再删同一导线报 `PRIMITIVE_NOT_FOUND` | 删除顺序：标签/符号 → 导线 → 器件；并对 `PRIMITIVE_NOT_FOUND` 做幂等 |
| 13 | `pcb_Primitive.findPrimitives` | 裸调用报 `INVALID_PARAM`「至少需要一个过滤条件」 | 传 `locked:false` 当万能条件 |
| 14 | `pcb_PrimitiveComponent.create` 的位号 | 自动分配 R1/R2/R3…，**不能指定** | 创建后 `modify({designator})` 再改 |
| 15 | `lib_Footprint.getGeometry(fpUuid, projectId)` | 抛 `Cannot read properties of undefined (reading 'slice')` | 必须传 `'project'` 字面量或系统库 UUID，**不能传工程 UUID** |
| 16 | `sch_Netlist.getNetlist` 的 `EasyEDA` 类型 | PCB 侧 `pcb_ManufactureData.getNetlistFile('EasyEDA')` 返回 `undefined`（原理图侧可用） | 需要文件用 `JLCEDA` / `Protel2` |
| 17 | `while` 紧循环轮询就绪 | 会**饿死工程加载任务**，90 s 仍 `undefined` | 每轮 `await sleep(400)` 让出宏任务 |
| 18 | 同一会话重复 `openDocument` | 偶发返回 `undefined` | 重试一次即可（不是等待屏障，是重试） |

---

## 7. 工具函数层与 MCP 接口

`scripts/probe_agent_loop.py` 里的 `AgentToolkit` 把上述每一步都封装成**标准 Python 工具函数**，
签名与 `TOOL_SCHEMAS` 中的 MCP 定义一一对应：

```python
tk = AgentToolkit(session=session, cli=LcedaCli())
tk.boot()                                   # 状态感知
tk.sch_read() / tk.pcb_read()               # 读取
tk.sch_update_component(pid, {"Value": "9.9k"})
tk.sch_add_component(keyword, x, y, designator)
tk.sch_add_wire(line, net) / tk.sch_add_net_label(net, x, y) / tk.sch_add_net_flag(...)
tk.pcb_add_component(keyword, layer, x, y, designator=...)
tk.pcb_move_component(pid, x, y, rotation) / tk.pcb_move_silk(attr_id, x, y)
tk.pcb_create_track(net, layer, start, end, width) / tk.pcb_modify_track(pid, {"lineWidth": 20})
tk.drc_check() / tk.erc_check()             # 复验
tk.sch_remove(...) / tk.pcb_delete_tracks(...)  # 回滚
```

导出 MCP 工具定义（17 个工具，可直接挂到任意支持 MCP 的大模型客户端）：

```bash
python scripts/probe_agent_loop.py --emit-mcp-schema
# -> docs/mcp_tools.generated.json
```

**多模型兼容设计**：工具层只依赖 CLI 的 JSON 信封，不绑定任何厂商 SDK；
同一套 `TOOL_SCHEMAS` 可以同时喂给 Claude / GPT / 本地模型，
用例与判定标准完全一致。

---

## 8. 给上层 Agent 的推荐工作流

```text
open(--headless) ──► 轮询就绪(让出宏任务) ──► boot 定位工程/原理图/PCB
        │
        ├─► sch_read / pcb_read          （读：器件、引脚真实坐标、网表、图元）
        │
        ├─► [决策] 改哪个器件 / 走哪根线
        │
        ├─► sch_*/pcb_* 写入
        │      └─► waitForPersistReady + waitForAllDocsConsistent   （两道屏障）
        │
        ├─► 回读验证（Source get / getGeometry，或重跑 read）
        │
        ├─► drc_check / erc_check        （验：结构化违规 + 坐标/位号定位）
        │
        └─► 不满意则回滚（sch_remove / pcb_delete_*）──► 再次 drc/erc 复验
```

**判定口径建议**（直接写进 System Prompt）：

1. `invoke` 返回 `ok:true` **不等于**操作成功，必须看 `value` 或让 JS 抛错。
2. 写后立刻读到旧值**不代表写失败**，先确认两道屏障已返回。
3. ERC 布尔门禁在 `strict=true` 下把 warn 也算不通过，要区分 error 与 warn 请看明细。
4. DRC 的 `Netlist Error` 是"原理图改了但没同步到 PCB"，用 `importChanges(undefined, true)` 消除。
5. 任何写操作都要能回滚；回滚后必须重跑一次 DRC/ERC 证明回到基线。

---

## 9. 复现

```powershell
# 闭环探测（读 -> 改 -> 验 -> 回滚），在 sandbox_demo 上执行
python scripts/probe_agent_loop.py

# 只读探测真实工程（不写入、不复验、不回滚）
python scripts/probe_agent_loop.py --project "555呼吸灯板" --read-only

# 保留无头会话便于人工复查
python scripts/probe_agent_loop.py --keep-session

# 导出 MCP 工具定义
python scripts/probe_agent_loop.py --emit-mcp-schema
```

产物：
- `logs/agent_loop/<时间戳>/report.json` —— 结构化实测报告（含每次调用的耗时与返回）
- `logs/agent_loop/<时间戳>/run.log` —— 控制台全文
- `logs/agent_loop/last_run.log` —— 最近一次
- `tmp/agent_loop/*.js` —— 每次 `invoke` 实际执行的 JS 源码（可审计）
- `tmp/agent_loop/last_state.json` —— 待清理图元队列（异常中断后下次自动回滚）
