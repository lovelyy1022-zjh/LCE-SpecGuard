# PCB Source / 制造文件导出能力实测笔记

> 探测脚本：`scripts/probe_pcb_and_export.py`
> 实测日期：2026-12-09
> 客户端：嘉立创EDA专业版 `JLCEDA Pro 4.1.126.e878aa07`（编辑器运行时 `4.1.126`，`isClient=true`）
> 桥接：`connected=true`、`versionMatch=true`；运行模式 `HALF_OFFLINE`
> 探测对象：`555呼吸灯板`（双层板，31 器件 / 109 焊盘 / 307 走线 / 15 过孔 / 2 覆铜 / 25 网络 / 1149 个图元）
> 原始报告：`logs/probe/<时间戳>/probe_report.json`

---

## 0. 结论摘要（先看这一段）

1. **生产包可以全自动导出，不需要任何保存对话框。**
   Gerber（含钻孔/板框/阻焊/丝印/钢网）、坐标文件（CSV/XLSX）、BOM（CSV/XLSX）、
   嘉立创网表（.enet）、Protel2 网表（.net）、IPC-D-356A 测试点文件，
   全部经 `pcb_ManufactureData.getXxxFile()` 取到 `File` 对象，
   再经 `sys_FileSystem.saveFileToFileSystem(目录URI, file, 文件名)` 直接落盘，返回 `true`。
   **没有"必须点保存对话框"的限制**——`sys_FileSystem.saveFile()`（public）才是弹窗那个，CLI 里不要用。

2. **PCB 侧 Source API 基本不存在，真值提取必须走画布 `PCB_Primitive*` 系列。**
   `pcb_SourceDocument`、`pcb_SourcePrimitivePad`、`pcb_SourcePrimitiveTrack`、
   `pcb_SourcePrimitiveVia`、`pcb_SourceNet`、`pcb_SourceLayer` 在运行时**全部 UNDEFINED**；
   唯一存在的 `pcb_SourcePrimitiveComponent` 只有一个 `addFromLibraryFile`（alpha，无 help）。
   即：**PCB 没有可用的"异步 Source 快路径"，只能开文档 + 屏障 + 读画布图元**。

3. **一条硬边界：`getGerberFile` 的 `layers` 参数只要非空就返回 `undefined`。**
   `layers=[]` 或省略 → 正常出包（默认导全套层）；
   `layers=[{layerId:1,...}]` / `[1,2,11]` / `[999]` → 一律 `undefined`，**不报错**（静默失败）。
   当前构建**无法自定义 Gerber 层列表**，只能整包导出后自行筛层。

4. **坐标系是 mil，且是"数据原点"，与画布坐标不同。**
   图元状态（`getState_X` / `StartX` 等）与 `findPrimitives` 的 bbox 全部为 mil；
   坐标文件（CPL）输出为 mm（可切 mil）；两者换算 `mm = mil × 0.0254` 完全对得上（820 mil → 20.828 mm）。

---

## 1. 探测方法（为什么这些结论可信）

| 手段 | 做法 | 目的 |
| --- | --- | --- |
| 运行时反射 | `invoke` 内遍历 `eda` 命名空间，对每个对象沿原型链收集函数名 | 绕过 `doc api` 的可见性裁剪，确认方法**真实存在** |
| 实际调用 | 对每个候选方法真调一次，记录返回值/抛错原文 | 区分"文档没写"和"调用不了" |
| 落盘校验 | 导出后不信返回值，直接读磁盘：ZIP 清单、CSV 魔数与表头、IPC-D-356A 头 | 证明文件**真的有效**，不是 0 字节 |
| 负向验证 | 故意传非法层号、非法区域、非私有化接口 | 把"没试过"变成"证伪" |

红线遵守：全程未直接读写 `.eprj3` 内部文件；所有真值经 `invoke` 从编辑器内存取出。
打开/切换文档后固定走三道屏障：`DMT_EditorControl.waitForDocumentReady` →
`SCH_Document.waitForAllDocsConsistent` → `SCH_SourceDocument.waitForPersistReady`（落盘前）。

### 1.1 一个必须知道的坑：工程 open 之后不能立刻读

`DMT_Project.waitForReady(undefined, 60000)` 在无头会话里**会在工程尚未加载时立即返回**，
随后 `getCurrentProjectInfo()` 返回 `undefined`，直接 `.uuid` 就炸。
实测时序（`open --path ... --headless true` 之后轮询）：

| 时刻 | `getReadyState()` | 有工程 | PCB 数 |
| --- | --- | --- | --- |
| 4 ms | `notLoaded` | false | 0 |
| 2250 ms | `loading` | false | 0 |
| 2966 ms | `ready` | true | 0 |
| 4557 ms | `ready` | true | 1 |

**正确做法**：轮询 `getReadyState()` **并且** 轮询 `dmt_Pcb.getAllPcbsInfo()` 非空，
两者都满足再往下走（脚本里就是 `bootTimeline` 那段）。
注意 `ready` 只代表"工程数据层就绪"，工程树/文档列表还要再等约 1.5 s。

另：`eda.dmt_Board.getAllBoards` **不存在**（help 里有、运行时没有），实际是 `getAllBoardsInfo`。
这就是"严禁盲信 `doc api`"的活例子。

---

## 2. 已验证可用的 API 清单

### 2.1 会话 / 工程 / 文档

| API | 签名要点 | 实测返回 | 备注 |
| --- | --- | --- | --- |
| `dmt_Project.getCurrentProjectInfo()` | 无参 | `{uuid, name, friendlyName, data:[Board...]}` | 工程加载完成前返回 `undefined` |
| `dmt_Project.getReadyState()` | 无参 | `notLoaded / loading / ready / failed` | 推荐的启动屏障 |
| `dmt_Pcb.getAllPcbsInfo()` | 无参 | `[{uuid, name, parentBoardName}]` | 工程 open 后约 4.5 s 才有内容 |
| `dmt_Board.getAllBoardsInfo()` | 无参 | `[Board...]` | **不是** `getAllBoards` |
| `dmt_EditorControl.openDocument(uuid)` | `(documentUuid, splitScreenId?)` | `tabId`（形如 `<pcbUuid>@<projectUuid>`） | 返回 `undefined` 表示打开失败；实测耗时 ~4.0–4.5 s |
| `dmt_EditorControl.waitForDocumentReady(tabId, ms)` | `(uuidOrTabId, timeoutMs?)` | `true` | `openDocument` 返回时通常已就绪（0–1 ms） |
| `sch_Document.waitForAllDocsConsistent({timeoutMs})` | `{ok, timeout, startTime, endTime}` | `ok:true, timeout:false` | 名字是 `sch_`，但 **PCB 文档也用它**；PCB 编辑器激活时有效 |
| `sch_SourceDocument.waitForPersistReady({projectId})` | `{ok, value:{isFolder, pendingDocs, pendingManifest}}` | `pendingDocs:[]`，23–36 ms | 落盘屏障；云端工程返回 `notApplicable` |

### 2.2 生产包导出（`eda.pcb_ManufactureData`，全部 `beta`）

统一模式：`const f = await eda.pcb_ManufactureData.getXxx(...); await eda.sys_FileSystem.saveFileToFileSystem(目录URI, f, 文件名)`

| 方法 | 实测参数 | 产出 | 实测大小 | 状态 |
| --- | --- | --- | --- | --- |
| `getGerberFile(fileName?, colorSilkscreen?, unit?, digitalFormat?, other?, layers?, objects?)` | `'PROBE_Gerber'` | `application/zip`，15 个文件 | 72 347 B | ✅ 可用（**`layers` 必须留空**） |
| `getPickAndPlaceFile(fileName?, fileType?, unit?)` | `('PROBE_PnP','csv','mm')` | UTF-16LE + TAB 的 CSV | 12 870 B | ✅ 可用 |
| 同上 | `('PROBE_PnP','xlsx','mm')` | xlsx | 9 921 B | ✅ 可用 |
| 同上 | `('P_mil','csv','mil')` | CSV（mil） | 12 582 B | ✅ 可用 |
| `getBomFile(fileName?, fileType?, template?, filterOptions?, statistics?, property?, columns?)` | `('PROBE_BOM','xlsx')` | xlsx（`PK` 魔数） | 8 282 B | ✅ 可用 |
| 同上 | `('PROBE_BOM','csv')` | UTF-16 CSV | 3 232 B | ✅ 可用 |
| `getNetlistFile(fileName?, netlistType?)` | `'JLCEDA'` | `.enet`（嘉立创网表 JSON） | 69 989 B | ✅ 可用 |
| 同上 | `'Protel2'` | `.net` | 36 038 B | ✅ 可用 |
| 同上 | `'DISA'` / `'DSNET'` / `'Allegro'` / `'PADS'` | `.dnet` / `.dsnet` / `.tel` / `.asc` | 29 375 / 35 393 / 2 045 / 1 870 B | ✅ 可用（Allegro/PADS 仅 2 KB，属正常精简格式） |
| 同上 | `'EasyEDA'` | **`undefined`** | — | ❌ 不可用 |
| `getIpcD356AFile(fileName?)` | `'PROBE_IPC356'` | `.356a`（ASCII，含 P/J/327 记录） | 15 306 B | ✅ 可用，**可作焊盘坐标第二真值源** |
| `getTestPointFile(fileName?, fileType?)` | `('PROBE_TP','csv')` | CSV | 44 B（本板无测试点） | ✅ 可用 |
| `getDxfFile(fileName?)` | `'PROBE_DXF'` | DXF | 1 495 046 B | ✅ 可用（可做板框/丝印几何核对） |
| `getOpenDatabaseDoublePlusFile(fileName?)` | `'PROBE_ODB'` | `.tgz`（ODB++） | 53 930 B | ✅ 可用 |
| `getFlyingProbeTestFile()` | 无参 | `.zip` | 2 570 B | ✅ 可用 |
| `getAltiumDesignerFile()` | 无参 | `.zip` | 140 118 B | ✅ 可用 |
| `getPadsFile()` | 无参 | `.zip` | 33 269 B | ✅ 可用 |
| `getPcbInfoFile()` | 无参 | `PCB_INFO`（纯文本） | 720 B | ✅ 可用 |
| `getInteractiveBomFile()` | 无参 | `.html` | 63 071 573 B | ⚠️ 可用但 60 MB，慎用 |

**Gerber 包内容（实测，默认参数）**

```text
Gerber_TopLayer.GTL                 60 256
Gerber_BottomLayer.GBL              21 695
Gerber_TopSilkscreenLayer.GTO       33 445
Gerber_BottomSilkscreenLayer.GBO       631
Gerber_TopSolderMaskLayer.GTS        5 274
Gerber_BottomSolderMaskLayer.GBS     1 226
Gerber_TopPasteMaskLayer.GTP        24 113
Gerber_BoardOutlineLayer.GKO           736
Gerber_DocumentLayer.GDL             3 527
Gerber_DrillDrawingLayer.GDD       124 269
Drill_PTH_Through.DRL                  919
Drill_NPTH_Through.DRL                 238
Drill_PTH_Through_Via.DRL              516
FlyingProbeTesting.json             11 568
PCB下单必读.txt                         94
```

即：**信号层 + 阻焊 + 丝印 + 钢网 + 板框 + PTH/NPTH 钻孔一次拿全**，无需分步导出。

**坐标文件（CPL）实测表头与首行**

```text
Designator  Device  Footprint  Mid X  Mid Y  Ref X  Ref Y  Pad X  Pad Y  Pins  Layer  Rotation  SMD  Comment  Value  Type  Supplier  Datasheet
"C1"  "CL10B103KB8NNNC"  "C0603"  "20.828mm"  "14.478mm"  "20.828mm"  "14.478mm"  "20.128mm"  "14.478mm"  "2"  "T"  "0"  "Yes"  "10nF"  "10nF"  ""  "LCSC"  "https://..."
```

- 编码：**UTF-16LE**（魔数 `FF FE`）+ **TAB 分隔**，且**无扩展名**（`f.name` 是 `PROBE_PnP`）。
  直接用 `utf-8` 读会乱码，按 `\xff\xfe` 判编码再解码。
- `Layer` 字段：`T` = 顶层、`B` = 底层。
- `Rotation` 与源工程 `getState_Rotation` **同值**（C6 源工程 90°，CPL 也是 90）。
  → **Case 2 的"旋转角偏移 90°"注入，判定基准就是这两个数的一致性**。

### 2.3 PCB 图元读取（`eda.pcb_Primitive*`）

| API | 实测返回 | 用途 |
| --- | --- | --- |
| `pcb_PrimitivePad.getAll(layer?, net?, primitiveLock?, padType?)` | `IPCB_PrimitivePad[]`（本板 109） | 焊盘真值 |
| `pcb_PrimitivePad.get(primitiveId)` | 单个对象 | 按 ID 取 |
| `pcb_PrimitiveLine.getAll(net?, layer?, primitiveLock?)` | 307 条 | 走线（直线段） |
| `pcb_PrimitiveArc.getAll(...)` | 本板 0 条 | 圆弧走线（`getState_ArcAngle`） |
| `pcb_PrimitiveVia.getAll(net?, primitiveLock?)` | 15 个 | 过孔 |
| `pcb_PrimitivePour.getAll()` | 2 个 | 覆铜**边框**（含 `getState_ComplexPolygon`） |
| `pcb_PrimitivePoured.getAll()` | 2 个，共 47 个填充区域 | 覆铜**实际填充**几何 |
| `pcb_PrimitiveComponent.getAll(layer?, primitiveLock?)` | 31 个 | 器件 |
| `pcb_PrimitiveComponent.getAllPinsByPrimitiveId(id)` | 引脚焊盘数组 | **器件内焊盘唯一入口** |
| `pcb_PrimitiveComponent.getAllPropertyNames()` | 属性名数组（25+） | BOM 字段枚举 |
| `pcb_Primitive.findPrimitives({bbox|layers|types|net|locked, cursor?, limit?})` | `{items, hasMore, nextCursor?, total}` | 全板普查/分页；`limit` 1–1000 |
| `pcb_Primitive.getPrimitivesBBox(ids)` | `{minX,minY,maxX,maxY}` | 精确包围盒 |
| `pcb_Net.getAllNets()` | `[{net, color, length}]`（25 个） | 网络清单 + 网络总长 |
| `pcb_Net.getAllNetsName()` | `string[]` | 只要名字 |
| `pcb_Net.getNetlist()` | 网表 JSON 字符串 | **Ground Truth** |
| `pcb_Layer.getAllLayers()` | 260 条 `{id,name,type,color,...}` | 层 ID ↔ 名称 |
| `pcb_Layer.getStackup()` | `{layers:[{layerId,layerName,layerType,kind,material,thickness}], totalThickness, unit}` | 物理叠层/铜厚/介质 |

#### 焊盘（`IPCB_PrimitivePad`）字段与实测样本

`getState_*` 全量：`PrimitiveId / PrimitiveType / PrimitiveLock / Layer / Net / PadNumber / X / Y / Rotation / Pad / Hole / HoleOffsetX / HoleOffsetY / HoleRotation / Metallization / PadType / SolderMaskAndPasteMaskExpansion / HeatWelding / SpecialPad`

`getState_Pad` 的形状编码（实测四种都遇到了）：

| 形状 | 返回 | 实测样本 |
| --- | --- | --- |
| 矩形 | `['RECT', 宽, 高, 圆角]` | `['RECT', 31.5, 35.4, 0]`（C1 的 0603 焊盘） |
| 长圆 | `['OVAL', 宽, 高]` | `['OVAL', 47.2, 70.9]` |
| 圆形 | `['ELLIPSE', 宽, 高]` | `['ELLIPSE', 60, 60]` |
| 复杂多边形 | `['POLYGON', [x,y,'L',x,y,...,x,y]]` | 异形焊盘，坐标已是绝对坐标（mil） |

`getState_Hole`：`null`（SMD）或 `['ROUND', 直径]` 或 `['SLOT', 宽, 高]`。
实测 `['ROUND', 14.1732]`、`['SLOT', 31.496, 47.244]`。

`getState_SolderMaskAndPasteMaskExpansion`：`{topSolderMask, bottomSolderMask, topPasteMask, bottomPasteMask}`（mil，可负）。
实测出现 `topPasteMask: -3937` —— 这是**该焊盘不参与钢网**的哨兵值（插件孔），不是 4 cm 的扩展量，
解析时不能当成物理尺寸用。**Case 2 的"阻焊开窗缺失"判定就落在这个字段上。**

完整样本（JSON 原样）：

```json
{ "primitiveId": "5eba2f799958cb66e14", "padNumber": "2", "net": "GND", "layer": 1,
  "x": 847.6, "y": 570, "rotation": 0,
  "pad": ["RECT", 31.5, 35.4, 0], "hole": null, "metallization": true,
  "solderMask": {"topSolderMask": 2, "bottomSolderMask": 2, "topPasteMask": 0, "bottomPasteMask": 0} }
```

层分布实测：`{1: 100, 12: 9}` —— 层 12 是**封装内嵌图元**（`MULTI`），
`pad.getAll()` 的 help 明确说明"不含封装内嵌图元"，但实测 9 个层 12 焊盘**是**出现在 `getAll()` 里的
（异形孔/定位孔），所以**不能只依赖 `getAll()` 也不该假设它漏，应按层 ID 过滤后再判**。

#### 走线（`IPCB_PrimitiveLine`）

字段：`PrimitiveId / Net / Layer / StartX / StartY / EndX / EndY / LineWidth / PrimitiveLock`
（另有实例方法 `getAdjacentPrimitives()`、`getEntireTrack()` 可把同网络连续段串成整条走线）

```json
{ "primitiveId": "72f26ba0351993c7", "layer": 1, "net": "LED_K",
  "start": [1008.8074, 287.3993], "end": [1041.6174, 287.3993], "width": 10 }
```

本板 307 条走线全部 `LineWidth = 10`（mil），层分布 `{1: 284, 2: 23}`。

#### 圆弧（`IPCB_PrimitiveArc`）

比直线多两个字段：`getState_ArcAngle`（弧度角）、`getState_InteractiveMode`。
本板无圆弧，字段以 help 的 `typeFields` + 同类对象原型链确认（两者一致）。

#### 过孔（`IPCB_PrimitiveVia`）

字段：`PrimitiveId / Net / X / Y / HoleDiameter / Diameter / ViaType / DesignRuleBlindViaName / SolderMaskExpansion`

```json
{ "primitiveId": "318dbda53073ce13", "net": "CC2", "x": 313.1392, "y": 1159.9971,
  "diameter": 24, "holeDiameter": 12, "viaType": 0, "blindViaName": "" }
```

`ViaType`：`0` 通孔 / `1` 盲埋孔 / `2` 缝合孔。
**盲埋孔没有直接的首末层字段**，只能靠 `DesignRuleBlindViaName` 关联 `pcb_Drc.getRuleConfiguration()` 的规则名反查——
**这是 Case 3（4 层板盲埋孔）的主要不确定点，需要在 Case 3 建板后复测。**

#### 覆铜（`Pour` 边框 vs `Poured` 填充）

- `pcb_PrimitivePour`：`Net / Layer / ComplexPolygon / PourFillMethod / PourName / PourPriority / PreserveSilos / LineWidth`
  实测 `complexPolygon = {"polygon":[20,20,"L",20,1555,1949,1555,1949,20,20,20]}`（板框级 GND 铺铜，mil）
- `pcb_PrimitivePoured`：`Layer / PourPrimitiveId / PourFills[]`
  实测 2 个 Poured 共 **47 个填充区域**，每个区域是 `{path:{complexPolygon:[...含 'ARC' 段的混合指令...]}}`

→ **反向网表重建必须用 `Poured` 的真实填充几何，`Pour` 的边框不能当作铜箔区域**（边框是禁布/边界，不是铜）。

#### 器件（`IPCB_PrimitiveComponent`）

`getState_*` 全量：`PrimitiveId / PrimitiveType / Component / Footprint / Layer / X / Y / Rotation / PrimitiveLock / AddIntoBom / Model3D / Designator / Pads / Name / UniqueId / Manufacturer / ManufacturerId / Supplier / SupplierId / OtherProperty`

实测（注意 `Pads` 是**对象数组**，不是 JSON 字符串，早先误 `JSON.parse` 会炸）：

```json
{ "designator": "C1", "footprint": "C0603", "layer": 1, "x": 820, "y": 570, "rotation": 0,
  "addIntoBom": true, "uniqueId": "gge23", "padCount": 2,
  "pads": [ {"padNumber":"2","net":"GND","x":847.6,"y":570,"rotation":0,"layer":1,"shape":"RECT"},
            {"padNumber":"1","net":"CONT1","x":792.4,"y":570,"rotation":0,"layer":1,"shape":"RECT"} ] }
```

**旋转角实测（本板）**：`{0: 28, 90: 3}`，三个 90° 器件是 C6 / R3 / R14。
器件焊盘的 `getState_Rotation` **等于器件旋转角**（C6：器件 90°，两个焊盘也都是 90°），
焊盘 `X/Y` 是**已应用旋转后的绝对坐标**（C6 在 (540,880)，焊盘落在 (540,907.6) 与 (540,852.4)）——
**不要再用器件坐标 + 封装内相对坐标自己转一遍**，会重复旋转。

**层属性**：`Layer: 1` = 顶层，`2` = 底层（本板 31 个器件全在顶层）。

#### 网表（Ground Truth，`pcb_Net.getNetlist()`）

返回**字符串**，`JSON.parse` 后顶层键：
`version / projectId / components / designRule / netClass / equalLengthNetGroup / differentialPair / differentialPairGroups`

**关键：连接关系不在 `nets` 字段里**（没有 `nets` 键，一开始按 `parsed.nets` 数会得到 0）。
真实结构是：

```text
components[uniqueId].props         -> 器件属性（Designator / Footprint / Value / Supplier Part / PCB Layer ...）
components[uniqueId].pinInfoMap    -> { "<引脚号>": { name, number, net, ... } }
designRule[netName]                -> 该网络的规则映射
```

实测：31 个器件、**109 个引脚行**、**25 个网络**——与 `pad.getAll()` 的 109 个焊盘**逐一对上**。
这正好给了 FabVerify 一个天然的等价判据：`Σ pinInfoMap 行数 == pad.getAll().length`，
再逐焊盘比对 `(designator, padNumber) -> net`。

```json
{"uniqueId":"gge23","designator":"C1","pinNumber":"1","pinName":"","net":"CONT1"}
{"uniqueId":"gge23","designator":"C1","pinNumber":"2","pinName":"","net":"GND"}
```

#### 层与叠层

- `getAllLayers()` 返回 **260 条**（含全部内层/自定义层/机械层），字段 `{id, name, type, color, transparency, layerStatus, locked}`
- `getStackup()` 返回物理叠层：本板 `totalThickness = 62.994 mil`，`unit: "mil"`
  铜层 `thickness ≈ 1.379 mil`，介质 `FR4, 59.449 mil, εr=4.5`
- **层 ID 常量**（`EPCB_LayerId`）：1 顶层 / 2 底层 / 3 顶丝印 / 4 底丝印 / 5 顶阻焊 / 6 底阻焊 / 7 顶钢网 / 8 底钢网 / 11 板框 / 12 MULTI / 13 DOCUMENT / 15+ 内层 1–30 / 47 HOLE / 71+ 自定义层
- 实测图元层分布：`{1:463, 2:32, 3:352, 7:40, 11:1, 12:26, 13:21, 48:31, 49:31, 50:109, 51:43}`
  其中 **层 11 只有 1 个图元 = 板框 Polyline**，bbox `(-5,-5) ~ (1974,1580)` mil；
  层 48–51 是封装内部层（器件轮廓/焊盘标记等）。

#### 全板图元普查（`findPrimitives` 分页取尽）

| 类型 | 数量 | | 层 | 数量 |
| --- | --- | --- | --- | --- |
| Line | 307 | | 1 Top | 463 |
| Polyline | 275 | | 2 Bottom | 32 |
| Fill | 244 | | 3 TopSilk | 352 |
| Pad | 109 | | 7 TopPaste | 40 |
| Attribute | 98 | | 11 BoardOutline | 1 |
| Poured | 55 | | 12 Multi | 26 |
| Component | 31 | | 13 Document | 21 |
| Via | 15 | | 48–51 封装内层 | 234 |
| Region | 13 | | | |
| Pour | 2 | | **合计** | **1149** |

> `findPrimitives` **必须至少给一个过滤条件**，裸调用报 `INVALID_PARAM`；
> 用 `locked: false` 当万能条件即可（本板无锁定图元）。

### 2.4 DRC / DFM / 规则

| API | 实测 | 说明 |
| --- | --- | --- |
| `pcb_Drc.check(strict, userInterface, includeVerboseError)` | `true` | 非交互门禁写法：`check(true, false, false)` |
| `pcb_Drc.checkDetailed({includeGroups})` | `{state:'passed', totalCount:0, failedItems:0, groups:[...]}` | 分组名固定 8 类 |
| `pcb_Drc.getDrcResult()` | 同上结构（不重跑） | 未跑过时 `state='notChecked'` |
| `pcb_Drc.getNetRules()` | 25 条网络规则 | 字段见下 |
| `pcb_Dfm.getDfmAvailability()` | `{available:false, reason:'NOT_PRIVATE', buildType:'unknown'}` | 非私有化构建不可用 |

**DRC 分组名（8 类，实测原样）**：
`Clearance Error` / `Clearance Error in the same footprint` / `Physical Error` /
`Differential Pair Error` / `Connection Error` / `Netlist Error` /
`Panel Interference` / **`Creepage Error`**

> **`Creepage Error` 这一类直接对应 Case 2 的"高压/低压爬电间距违例"**——引擎可以借 DRC 交叉验证自己的判定，
> 但**不能把 DRC 当唯一真值**（Case 2 要求"定位到具体焊盘坐标"，DRC 只给类别与计数）。

**网络规则字段（`getNetRules()` 每条）**：
`type, name, Safe Spacing, Copper Safe Spacing, Plane Safe Spacing, Track, Net Length Range, Net Length Tolerance, Blind/Buried Via, Via Size, Plane Zone, Copper Zone, Solder Mask Expansion, Paste Mask Expansion, Creepage Distance, targetNet`

> **`Creepage Distance` 是每网络可配的规则名**（本板全部为 `null`，即未配置）。
> Case 2 注入"爬电不足"时，应先把目标网络的 `Creepage Distance` 规则设成期望值，
> 否则 DRC 不会报，引擎只能靠几何自算。

---

## 3. 不可用 / 受限能力边界（实测证伪，非"没试过"）

| 能力 | 现象 | 结论 / 应对 |
| --- | --- | --- |
| `pcb_ManufactureData.getManufactureData()` | 抛 `错误：本接口仅私有化部署版本有效！` | **一键制造包不可用**；改为逐 API 取 `File` 再落盘 |
| `getGerberFile(..., layers: [非空数组], ...)` | 返回 `undefined`，**不抛错**（`[1]` / `[1,2,11]` / `[999]` 全中） | **无法自定义 Gerber 层列表**。`layers=[]` 或省略才出包；要分层就整包导出后按文件名筛 |
| 同上，`layers=[]` 与省略的差异 | 空数组包内 **少 `FlyingProbeTesting.json`**（14 vs 15 个文件），GTP/GTS 字节略有差异 | 需要飞针文件时**必须省略 `layers` 参数**，不能传 `[]` |
| `getIpc2581CFile()` | 返回文件名正常（`IPC-2581C_PCB1_<date>.xml`）但 **内容只有 2 字节** | 名义可用、实际空壳 → **不可作为真值源** |
| `getNetlistFile(name, 'EasyEDA')` | 返回 `undefined` | 仅 `JLCEDA / Protel2 / DISA / DSNET / Allegro / PADS` 六种可用 |
| `pcb_Document.getPrimitivesInRegion(left, right, top, bottom)` | 抛 `单多边形验证不通过`（含负数/正数各种范围都失败） | **区域查询不可用** → 用 `findPrimitives({bbox})` 代替（bbox 要求 `top > bottom`，否则报 `min > max is not permitted`） |
| `pcb_Document.getPrimitiveAtPoint(x, y)` | 返回 `undefined`（传数据坐标与画布坐标都不中） | 不依赖它做点选 |
| `pcb_SourceDocument` / `pcb_SourcePrimitivePad/Track/Via/Net/Layer` | 运行时 **UNDEFINED** | PCB 无 Source 快路径 |
| `pcb_SourcePrimitiveComponent` | 只暴露 `addFromLibraryFile`，且 `doc api` 报 "标记为 @alpha，不下发给 help" | 仅能"从库文件放置器件"，**读不到任何 PCB 数据** |
| `dmt_SourcePcb` / `dmt_SourceBoard` | 只暴露 `addPcb/removePcb/updatePcb`、`addBoard/getAllBoards/getBoard/removeBoard`，均 alpha | 文档树管理可用，**图元级读不到** |
| `dmt_Board.getAllBoards` | help 里有，运行时 **不存在**（`is not a function`） | 用 `getAllBoardsInfo()` |
| `PCB_Dfm.checkDfm / getDfmRules` | 需私有化构建 | 本环境只能调 `getDfmAvailability()` 探活 |
| `sys_FileSystem.saveFile(file, name)` | 返回 `undefined`，文件不落盘（无头环境无 UI 可交互） | **CLI 里禁止用**，一律用 `saveFileToFileSystem` |
| `saveFileToFileSystem` + 目录不存在 | 返回 `false`（不抛错） | **必须先 `os.makedirs` 建目录**；返回 `true` 才是真落盘 |
| `saveFileToFileSystem` + 同名覆盖 | 两次写入同路径均返回 `true` | 可覆盖，无需先删 |
| 路径白名单 | 由 CLI `open` 打开的窗口带会话 id 可越白名单；用户手动开的窗口受 `getProjectsPaths()` 限制 | **FabVerify 必须自建 CLI 会话**，不能挂在用户窗口上 |

---

## 4. 对 LCE-FabVerify 的工程结论

### 4.1 导出链路：单模式即可，不需要"目录监听"兜底

原调研假设"可能需要自动导出 + 目录监听双模式"。实测结论：**不需要**。
`getXxxFile()` + `saveFileToFileSystem()` 已经能无对话框、确定性地把全部生产资料写到指定目录，
返回布尔值可直接作为成功判据。目录监听只保留为"用户手动导出"场景的可选补充，不进主链路。

唯一需要兜底的是 `saveFileToFileSystem` 的**静默 `false`**：
脚本必须 `makedirs` 且**逐个校验返回值为 `true` 并复核磁盘文件大小**（脚本 `verify_artifacts()` 即为此）。

### 4.2 真值提取链路

```text
open(--headless) -> 轮询 getReadyState + getAllPcbsInfo
  -> openDocument(pcbUuid) -> waitForDocumentReady
  -> waitForAllDocsConsistent
  -> 读 pcb_PrimitivePad/Line/Arc/Via/Pour/Poured/Component + pcb_Net.getNetlist + pcb_Layer.getStackup
  -> (落盘前) waitForPersistReady
```

### 4.3 三个 Case 的判定基准落点

| Case | 注入/验证点 | 对应已验证 API |
| --- | --- | --- |
| Case 1 零差异等价 | 网表逐焊盘等价 | `pcb_Net.getNetlist().components[].pinInfoMap` ↔ `pcb_PrimitivePad.getAll()` |
| Case 1 零差异等价 | 生产包完整性 | `getGerberFile` 的 15 个文件 + `getPickAndPlaceFile` 的 31 行 |
| Case 2 ① 旋转角偏移 90° | 源工程 `getState_Rotation` ↔ CPL `Rotation` 列 | 两者同值，偏移即不一致 |
| Case 2 ② 阻焊开窗缺失 / 丝印上焊盘 | `getState_SolderMaskAndPasteMaskExpansion`；丝印 Polyline（层 3/4）bbox 与 Pad bbox 相交 | `pcb_PrimitivePad` + `findPrimitives({layers:[3,4]})` + `getPrimitivesBBox` |
| Case 2 ③ 爬电/间隙不足 | 网络规则 `Creepage Distance` + 焊盘/走线 bbox 间距；DRC `Creepage Error` 交叉验证 | `pcb_Drc.getNetRules()` + `pcb_Drc.checkDetailed()` |
| Case 3 多层/盲埋孔 | `getStackup()` 的内层铜/介质；`ViaType=1` + `DesignRuleBlindViaName`；`Poured` 内电层填充 | **盲埋孔跨层范围待 Case 3 建板后复测（当前无样本）** |

### 4.4 仍然未知、必须在 Case 3 复测的

1. **盲埋孔的首末层**：`IPCB_PrimitiveVia` 没有 `StartLayer/EndLayer` 字段，只有 `DesignRuleBlindViaName`。
   需要 Case 3 建一个真盲埋孔板，验证能否从 `getRuleConfiguration()` 的规则名反查到跨层。
2. **内电层（负片）如何表示**：本板无内电层，`Poured` 在内层是否等价于负片铺铜，未验证。
3. **`getGerberFile` 的 `layers` 参数在 4 层板上是否同样失效**：目前只在 2 层板证伪。
4. **`findPrimitives` 的 `total` 在大板上限**：1149 个图元分 2 页取尽，万级图元未测性能边界。

---

## 5. 复现命令

```powershell
# 全量探测（自行 open/close 无头会话）
python scripts/probe_pcb_and_export.py

# 指定工程
python scripts/probe_pcb_and_export.py --project "555呼吸灯板"

# 复用已有会话并保留现场
python scripts/probe_pcb_and_export.py --session <session-id> --keep-session
```

产物：
- `logs/probe/<时间戳>/` —— 本次导出的全部生产文件 + `probe_report.json`
- `logs/probe/last_run.log` —— 最近一次控制台输出
- `tmp/probe/*.js` —— 每次 `invoke` 实际执行的 JS 源码（可审计）
