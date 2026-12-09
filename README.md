# LCE-FabVerify

> 面向嘉立创EDA专业版的**制造几何反向提取与生产包全等价核验引擎**
>
> `#嘉立创EDA AI生态热身赛` · `#LCE-FabVerify` · `#嘉立创EDA专业版` · `#MCP`

---

## 1. 项目定义

**LCE-FabVerify** 是一个把「源工程真值」与「生产包（Gerber / 钻孔 / 坐标 / BOM）」做**逐几何、逐网络等价核验**的引擎。

它不做设计，只做**打样前的最后一道闸门**：从嘉立创EDA专业版运行中的编辑器里，经 CLI `invoke` 提取
PCB 的焊盘、走线、过孔、覆铜、器件旋转角与完整网表（Ground Truth），
再把同一工程导出的生产包**反向解析回几何与网表**，两边逐项比对，
把"人眼看不出、打样后才炸"的问题在投产前定位到**具体焊盘 / 器件 / 坐标**。

一句话：**源工程说的 ≠ 生产包印的，就是它要抓的东西。**

---

## 2. 目标用户与痛点

### 2.1 目标用户

| 角色 | 典型场景 | 现在怎么干 |
| --- | --- | --- |
| **硬件工程师** | 打样前自查，改版后复检 | 打开 Gerber 浏览器逐层目检，凭经验扫一遍 |
| **NPI / 工艺工程师** | 量产前首件确认、供应商来料核对 | 人工比对坐标文件与 BOM，抽检几个位号 |
| **外包 / 兼职 PCB 设计者** | 交付前的自证 | 无标准流程，靠"应该没问题" |

### 2.2 痛点（按发生频率排序）

**① 人工核对 Gerber / 坐标文件 / BOM 与源工程的一致性，耗时且必漏。**
一块 30 器件的小板，逐项核对也要 20–40 分钟；上百器件的板子基本只能抽检。
漏检的代价是**一版打样费 + 一周工期**，高压/医疗/车规场景还要加上安全责任。

**② 贴片旋转角偏移（0° / 90° / 180° / 270° 混淆）——最典型、最隐蔽、最贵。**
坐标文件里的 `Rotation` 与封装库的 `0° 定义一旦错位，贴片机就会把器件转 90° 贴上去。
**这个错误在 Gerber 里完全看不出来**（焊盘还是那些焊盘），只有把坐标文件与源工程旋转角并排比才暴露；
而人眼对"这个 0603 到底是横着还是竖着"极不敏感。

**③ 高压隔离的爬电 / 电气间隙违例，肉眼几乎无法排查。**
爬电距离取决于**沿绝缘表面的最短路径**，不是直线距离；一条看似"离得挺远"的走线，
绕过阻焊开窗拐个弯就可能不满足。DRC 能报一类错误，但**不给到"哪两个焊盘之间、差多少 mil"**的定位，
工程师仍然要自己在图上找。

**④ 阻焊开窗缺失 / 连锡风险 / 丝印压焊盘。**
这类问题在 CAM 预览里是"能看见但看不出来"的——需要把阻焊层与焊盘层做布尔运算才知道开窗够不够，
需要把丝印层与焊盘层做相交测试才知道有没有压上去。人工做这两件事基本不可能。

### 2.3 为什么现有工具不够

- **Gerber 查看器**：只能看，不能"反向理解"，不知道哪个焊盘属于哪个网络。
- **EDA 自带 DRC**：规则驱动，报类别与计数，**不给跨文件的等价性结论**，也不覆盖"坐标文件与源工程是否一致"。
- **CAM 软件（CAM350 等）**：能做网表比对，但重、贵、需要人工导两层文件，无法嵌进自动化流水线。

**LCE-FabVerify 的差异化**：真值直接来自运行中的编辑器（不解析 `.eprj3` 磁盘文件，不做二次解释），
生产包反向解析回同一套几何模型，**同源、同单位、同坐标系**地比对，结论可定位到单个焊盘。

---

## 3. 目标验收表（3 个梯度测试 Case）

验收采用**梯度递进**设计：Case 1 证明"没有问题时不会误报"，Case 2 证明"有问题时一定抓到并定位"，
Case 3 证明"复杂拓扑下仍然成立且性能可接受"。三者缺一不可——
只做 Case 2 的引擎可能是"什么都报"，只做 Case 1 的引擎可能"什么都放过"。

### Case 1 —— 基础正向基准板（零差异等价）

| 项 | 内容 |
| --- | --- |
| **板卡定义** | 双层板；含常见阻容（0402/0603）、SOP 与 QFN 芯片、通孔与过孔、丝印、板框；单板器件数 30±10 |
| **目的** | 建立**零差异基线**：证明引擎在无缺陷工程上不产生假阳性 |
| **输入** | ① 源工程（经 CLI 提取的真值）② 同工程导出的生产包（Gerber 包 + 坐标文件 + BOM） |
| **判定链路** | 源工程真值提取 → 生产包导出 → 几何反向网表重建 → 双向等价比对 |
| **通过条件（全部满足）** | ① 网表等价：`Σ 反向重建的 (位号, 焊盘号) → 网络` 与源工程网表**逐条相等**，差异数 = 0<br>② 焊盘几何等价：焊盘数、形状、尺寸、中心坐标（容差 ≤ 1 mil）、所属层**全等**<br>③ 器件等价：位号、封装名、层属性、中心坐标、**旋转角**全等<br>④ 生产包完整性：Gerber 包层文件齐全（信号层 / 阻焊 / 丝印 / 钢网 / 板框 / PTH+NPTH 钻孔），坐标文件行数 = BOM 中 SMD 器件数<br>⑤ 假阳性率 = 0 |
| **已知可用 API** | `pcb_Net.getNetlist()`、`pcb_PrimitivePad.getAll()`、`pcb_PrimitiveComponent.getAll()`、`pcb_ManufactureData.getGerberFile()` / `getPickAndPlaceFile()` / `getBomFile()` |
| **当前状态** | 真值提取链路与导出链路**已实测打通**（见 `docs/api_probe_notes.md`）；反向解析器与比对器待实现 |

### Case 2 —— 高频工艺缺陷注入板（精准检出 + 定位）

| 项 | 内容 |
| --- | --- |
| **板卡定义** | 以 Case 1 为基线，**人为注入 3 类典型制造隐患**（每类至少 1 处，且位置已知作为标注真值） |
| **目的** | 证明引擎能 100% 检出且**定位到具体焊盘 / 器件坐标**，且不误伤未注入项 |
| **缺陷 ①** | **坐标文件器件旋转角偏移 90°**：在导出的 CPL 中把指定器件的 `Rotation` 改 90（源工程不变） |
| **缺陷 ②** | **阻焊开窗缺失 / 连锡风险 + 丝印上焊盘**：某焊盘 `SolderMaskExpansion` 置 0（开窗缺失）；某丝印图形 bbox 与焊盘 bbox 相交 |
| **缺陷 ③** | **高压网络与低压网络间爬电 / 电气间隙不足**：两网络焊盘/走线间距小于设定阈值 |
| **通过条件（全部满足）** | ① **检出率 = 100%**：3 类共 N 处注入全部报出，无漏报<br>② **定位精度**：每条告警必须带 `(位号, 焊盘号)` 或 `(x, y) mil` 坐标，且与标注真值偏差 ≤ 1 mil<br>③ **假阳性率 = 0**：未注入的器件/焊盘不得报出<br>④ 旋转角判定：源工程 `getState_Rotation` 与 CPL `Rotation` 列**同值**，偏移即不一致（已实测确认两者同值）<br>⑤ 爬电判定：优先读网络规则 `Creepage Distance`；未配置时由引擎按几何自算，DRC `Creepage Error` 仅作交叉验证 |
| **已知可用 API** | `pcb_PrimitivePad.getState_SolderMaskAndPasteMaskExpansion`、`pcb_Primitive.findPrimitives({layers:[3,4]})`、`pcb_Primitive.getPrimitivesBBox()`、`pcb_Drc.getNetRules()`、`pcb_Drc.checkDetailed()` |
| **当前状态** | 判定所需的字段与 API **已全部实测确认存在**；注入器与判定器待实现 |

### Case 3 —— 多层高密度复杂板（拓扑正确性 + 性能边界）

| 项 | 内容 |
| --- | --- |
| **板卡定义** | **4 层板**：含内电层（负片铺铜）、盲埋孔或密集 BGA / 排针、多网络交叉；器件数 ≥ 100，走线 ≥ 800 段 |
| **目的** | 证明复杂拓扑下反向连通性重建仍准确，并给出**性能边界**（耗时 / 内存 / 图元规模上限） |
| **通过条件（全部满足）** | ① **连通性重建准确率 ≥ 99.5%**：以源工程网表为真值，反向重建的连通分量与之一致<br>② **内层与盲埋孔正确归层**：每个焊盘/过孔必须落到正确层，盲埋孔跨层范围正确<br>③ **覆铜不误连**：内电层负片填充不得把不同网络短接<br>④ **性能**：单板全流程（真值提取 + 导出 + 反向 + 比对）≤ 10 min，峰值内存 ≤ 4 GB<br>⑤ Case 1 / Case 2 全部回归通过 |
| **已知可用 API** | `pcb_Layer.getStackup()`（叠层/铜厚/介质）、`pcb_PrimitivePoured.getState_PourFills()`（真实填充几何）、`pcb_PrimitiveVia.getState_ViaType` + `DesignRuleBlindViaName` |
| **已知风险** | ① `IPCB_PrimitiveVia` **没有 `StartLayer/EndLayer` 字段**，盲埋孔跨层只能靠 `DesignRuleBlindViaName` 反查规则<br>② 内电层负片在 `Poured` 中的表示方式**尚无样本验证**<br>③ `getGerberFile` 的 `layers` 参数在 2 层板已证伪失效，4 层板需复测<br>④ `findPrimitives` 万级图元的分页性能未测 |
| **当前状态** | 依赖的 API 已确认存在，但**盲埋孔跨层与内电层负片两项尚无实测样本**，需 Case 3 建板后复测 |

### 验收矩阵总览

| 维度 | Case 1 | Case 2 | Case 3 |
| --- | --- | --- | --- |
| 层数 | 2 | 2 | 4（含内电层） |
| 缺陷注入 | 无 | 3 类 | 无（复杂拓扑本身是考验） |
| 核心指标 | 假阳性 = 0 | 检出率 = 100% + 定位 ≤ 1 mil | 准确率 ≥ 99.5% + 性能上限 |
| 证明什么 | 不误报 | 不漏报 | 规模可用 |

---

## 4. CLI + MCP 双模架构

LCE-FabVerify 同时提供两种形态，**共用同一套核验内核**，区别只在"谁来驱动、谁来解读"。

### 4.1 模式 A：独立确定性 CLI 引擎

```text
┌──────────────────────────────────────────────────────────────┐
│  fabverify CLI（确定性，无 LLM 参与）                          │
│                                                              │
│  fabverify extract   → 源工程真值 (JSON)                      │
│  fabverify export    → 生产包 (Gerber/CPL/BOM/网表)            │
│  fabverify reverse   → 生产包反向几何 + 网表                    │
│  fabverify verify    → 等价核验报告 (JSON + HTML)              │
│  fabverify gate      → CI 门禁：差异数 > 0 则 exit 1           │
└──────────────────────────────────────────────────────────────┘
        │  lceda-pro invoke（唯一入口）
        ▼
┌──────────────────────────────────────────────────────────────┐
│  嘉立创EDA专业版（运行中，CLI 无头会话）                         │
│  PCB_Primitive* / PCB_Net / PCB_Layer / PCB_ManufactureData   │
└──────────────────────────────────────────────────────────────┘
```

**特点**：结果可复现、可比对、可进 CI。同一输入永远得到同一份报告，适合做**打样前的硬门禁**。

### 4.2 模式 B：MCP 服务器（自然语言核验报告解读与修复建议）

```text
┌────────────┐   MCP (stdio / http)   ┌────────────────────────┐
│ 大模型客户端 │ ◄────────────────────► │ fabverify-mcp server   │
│ Claude /    │   tools + resources    │  （包同一套核验内核）    │
│ GPT / 本地  │                        └────────────────────────┘
└────────────┘
```

**暴露的 MCP 工具（规划）**：

| 工具 | 作用 |
| --- | --- |
| `fabverify_extract_truth` | 提取源工程真值，返回结构化摘要 |
| `fabverify_export_package` | 导出生产包到指定目录 |
| `fabverify_verify` | 执行核验，返回差异列表 |
| `fabverify_explain` | 把差异列表翻译成人话 + 修复建议（**由大模型完成，引擎只提供事实**） |
| `fabverify_diff_pad` | 查询单个焊盘的源工程值 vs 生产包值 |

**关键设计原则：引擎给事实，模型给解释。**
MCP 层**不允许**模型修改核验结论，只允许它把事实组织成工程师能读的报告、
并给出"改哪个封装库的 `0°` 定义 / 调哪条网络规则的 `Creepage Distance`"这类建议。
核验的**判定权永远在确定性内核**，避免 LLM 幻觉污染门禁结果。

### 4.3 两种模式的关系

```text
                  ┌──────────────────────┐
                  │  核验内核 (Python)    │
                  │  extract/export/     │
                  │  reverse/verify      │
                  └──────────┬───────────┘
                    ┌────────┴────────┐
                    ▼                 ▼
              CLI 子命令         MCP tool handlers
              （确定性门禁）      （自然语言交互）
```

---

## 5. 环境基线

| 项 | 值 |
| --- | --- |
| 客户端 | 嘉立创EDA专业版 `D:\lceda-pro\lceda-pro.exe` |
| CLI 版本 | `JLCEDA Pro 4.1.126.e878aa07` |
| 编辑器运行时 | `4.1.126`（`isClient=true`） |
| Bridge 版本 | `4.1.126.e878aa07`（`versionMatch: true`） |
| 运行模式 | `HALF_OFFLINE`（半离线，本地 `.eprj3` 落盘可用） |
| 工程根 | `%USERPROFILE%\Documents\LCEDA-Pro\projects\` |
| Skill | `easyeda-cli`，源 `github.com/easyeda/easyeda-cli-skill` |
| 工具链 | Python 3.12.4 / Git 2.56.1 / Windows 11 |

---

## 6. 四条工程红线

本项目所有操作严格遵守以下红线，任何提交都不得违反：

1. **严禁直接读写 `.eprj3` 内部文件。**
   `.eprj3` 是双向同步的文件夹工程：编辑器保存立刻写盘，磁盘改动会被自动重载。
   并发读写会导致**工程损坏**；更重要的是，**解析磁盘文件得到的不是编辑器认可的真值**。
   一切工程真值（网表、焊盘坐标、封装旋转角、层叠结构）**必须经 `lceda-pro invoke` 调编辑器 API 提取**。

2. **严禁盲信 `doc api` 签名。**
   PCB 侧大量接口标记为 `@alpha` / `beta`，`doc api` 查不到不代表不存在，查得到也不代表能调。
   每个方法必须**在运行中的客户端内反射 + 实调**确认，结论记录进 `docs/api_probe_notes.md`。
   （实例：`dmt_Board.getAllBoards` 在 help 里有、运行时**不存在**。）

3. **严禁用固定 `sleep` 替代等待屏障。**
   打开/切换文档后必须走 `DMT_EditorControl.waitForDocumentReady` → `SCH_Document.waitForAllDocsConsistent`；
   落盘前必须走 `SCH_SourceDocument.waitForPersistReady`。三者是独立链路，按后续操作依赖择一或先后调用。
   工程刚 `open` 完还必须轮询 `DMT_Project.getReadyState()`（`waitForReady(undefined)` 在无头会话里会提前返回）。

4. **引脚坐标必须用 API 读取，严禁自行推算。**
   原理图侧用 `SCH_SourcePin.getGeometry()`（返回已应用旋转与镜像的 `side/length/direction/bodyBBox`）；
   PCB 侧焊盘坐标直接用 `getState_X/Y`，**已是应用旋转后的绝对坐标**，
   再用器件坐标 + 封装相对坐标自己转一遍会**重复旋转**。

---

## 7. 目录结构

```text
.
├── README.md                          本文件
├── .gitignore                         忽略规则（排除缓存与密钥，保留工程结构）
├── docs/
│   ├── api_probe_notes.md             PCB / 导出 API 实测笔记（可用清单 + 受限边界）
│   ├── agent_cli_capabilities.md      Agent 驱动 API 能力手册（读 → 改 → 验 闭环）
│   └── mcp_tools.generated.json       MCP Tool 定义（15 个工具，由脚本导出）
├── scripts/
│   ├── smoke_test.py                  CLI + Source API 冒烟测试（任务书 #001）
│   ├── probe_pcb_and_export.py        PCB 真值提取 + 生产包导出探测
│   └── probe_agent_loop.py            Agent 闭环能力探测 + 标准工具函数层
├── tests/
│   └── sandbox_demo/                  空白测试工程结构副本（只读存档，非活工程）
├── 方案_555呼吸灯板.md                 前序设计：555 呼吸灯板方案
├── 设计说明_555呼吸灯板.md             前序设计：设计说明
└── 输出/                              前序设计：产出文件
```

---

## 8. 快速开始

```powershell
# 1. 确认客户端已在运行（必须人工启动，Agent 不得自行拉起）
& 'D:\lceda-pro\lceda-pro.exe' doctor

# 2. CLI + Source API 冒烟测试
python scripts/smoke_test.py

# 3. PCB 真值提取 + 生产包导出全量探测
python scripts/probe_pcb_and_export.py
python scripts/probe_pcb_and_export.py --project "555呼吸灯板"

# 4. Agent 闭环能力探测（读 -> 改 -> 验 -> 回滚）
python scripts/probe_agent_loop.py
python scripts/probe_agent_loop.py --project "555呼吸灯板" --read-only
python scripts/probe_agent_loop.py --emit-mcp-schema
```

探测脚本会依次完成：`doctor` 桥接连通 → 无头会话 `open` → 轮询工程就绪 →
命名空间反射 → 三道等待屏障 → 图元/网表/叠层真值提取 →
生产包导出落盘 → 参数变体与负向验证 → DRC/DFM 探活 → **磁盘校验**。

产物：`logs/probe/<时间戳>/`（全部生产文件 + `probe_report.json`）、`logs/probe/last_run.log`、`tmp/probe/*.js`（可审计的 JS 源码）。

---

## 9. 已验证能力速查

> 完整清单见 `docs/api_probe_notes.md`。以下为结论级摘要。

| 能力 | 结论 |
| --- | --- |
| Gerber（信号/阻焊/丝印/钢网/板框/钻孔） | ✅ 一键导出 ZIP，15 个文件 |
| Excellon 钻孔（PTH / NPTH / Via） | ✅ 含在 Gerber 包内 |
| 坐标文件 CPL（CSV / XLSX，mm / mil） | ✅ 可用，UTF-16LE + TAB，无扩展名 |
| BOM（CSV / XLSX） | ✅ 可用 |
| 网表（JLCEDA / Protel2 / DISA / DSNET / Allegro / PADS） | ✅ 六种可用；`EasyEDA` ❌ |
| IPC-D-356A 测试点文件 | ✅ 可用（可作焊盘坐标第二真值源） |
| 焊盘 / 走线 / 圆弧 / 过孔 / 覆铜 / 器件 / 网表 / 叠层读取 | ✅ 全部可用 |
| 自定义 Gerber 层列表 | ❌ `layers` 非空即返回 `undefined`（静默失败） |
| 一键制造包 `getManufactureData` | ❌ 仅私有化部署 |
| DFM 检查 | ❌ 仅私有化部署（`NOT_PRIVATE`） |
| PCB 侧 Source API | ❌ 除 `pcb_SourcePrimitiveComponent.addFromLibraryFile` 外全部不存在 |
| 区域查询 `getPrimitivesInRegion` | ⚠️ 区域内确有图元时可用（实测命中 Component）；区域内无图元时返回 `[]` |

### 9.1 Agent 闭环能力（任务书 #002）

> 完整清单与调用模板见 `docs/agent_cli_capabilities.md`；工具定义见 `docs/mcp_tools.generated.json`。

| 能力 | 结论 |
| --- | --- |
| 原理图读取（器件 / 引脚真实坐标 / 完整网表） | ✅ `sch_PrimitiveComponent.getAll` + `sch_SourcePin.getGeometry` + `sch_Netlist.getNetlist` |
| PCB 读取（器件 / 焊盘 / 走线 / 过孔 / 板框） | ✅ `pcb_Primitive*` + `findPrimitives({layers:[11]})` |
| 原理图修改（改参数 / 放器件 / 加导线 / 网络标签 / 网络符号） | ✅ Source API，异步写入 |
| PCB 修改（放器件 / 移器件 / 移丝印 / 建走线 / 改线宽） | ✅ 画布 API（beta） |
| 原理图 ERC | ✅ `sch_Drc.check(strict, ui, verbose)`，返回结构化违规 |
| PCB DRC | ✅ `pcb_Drc.check` + `checkDetailed`，含分组与坐标定位 |
| **闭环复验（改 → DRC 变红 → 回滚 → 变绿）** | ✅ **已实测打通** |
| 原理图 Source 层 ERC `sch_SourceDrc.check` | ❌ 运行时「尚未实现」 |
| `sch_SourceNet.getConnections` / `sch_SourceNetlist.getNetlistInRegion` | ❌ 「尚未实现」 |

---

## 10. 路线图

| 阶段 | 内容 | 状态 |
| --- | --- | --- |
| M0 | CLI 环境 + Source API 连通性 + 等待屏障 | ✅ 完成 |
| M1 | PCB 真值提取 API + 生产包导出能力探测 | ✅ 完成（本次） |
| M2 | 生产包反向解析器（Gerber / CPL / BOM → 几何模型） | ⬜ 待做 |
| M3 | 等价核验内核 + Case 1 基准板 | ⬜ 待做 |
| M4 | 缺陷注入器 + Case 2 检出与定位 | ⬜ 待做 |
| M5 | 多层板支持 + Case 3 性能边界 | ⬜ 待做 |
| M6 | CLI 门禁 + MCP 服务器 | ⬜ 待做 |
| M-A1 | Agent 闭环能力探测（读 → 改 → 验）+ 工具函数层 + MCP Tool 定义 | ✅ 完成（本次） |
| M-A2 | Agent Skill / Workflow 编排（多模型跑同一套用例） | ⬜ 待做 |

---

## 11. 参考

- 官方 Skill 仓库：<https://github.com/easyeda/easyeda-cli-skill>
- 嘉立创EDA专业版：<https://lceda.cn>
- 实测笔记：`docs/api_probe_notes.md`
