# LCE-SpecGuard

> 面向嘉立创EDA专业版的**跨器件手册语义与电气安全裕量审查及自动修复 Agent**
>
> `#嘉立创EDA AI生态热身赛` · `#LCE-SpecGuard` · `#嘉立创EDA专业版` · `#MCP` · `#AIAgent`
>
> **赛道**：AI Agent 赛道 · 方向 9

---

## 1. 项目定位

**LCE-SpecGuard 是一个会「读手册、懂规格、能动手」的硬件审查 Agent。**

它不满足于「连线通不通」，而是追问**「这样连，器件受得了吗」**：
把原理图读成一张**带器件参数的电气拓扑图**，让大模型在其中做跨芯片的规格推理，
发现问题后**直接下发原子化补丁把原理图改对**，再用 ERC/DRC 做闭环复验。

一句话：**ERC 查的是「有没有接上」，SpecGuard 查的是「接上去会不会烧」。**

### 1.1 为什么现有工具不够

| 现有能力 | 能做什么 | 做不到什么 |
| --- | --- | --- |
| **EDA 自带 ERC** | 查悬空引脚、短路、重复网络名 | **完全不看器件参数**。5V 传感器直连 3.3V 非耐压 MCU IO，ERC 判「通过」——因为电气上是通的 |
| **DRC** | 查线宽、间距、钻孔 | 只管 PCB 几何，**看不见电气语义**。电容耐压不足，DRC 一个字都不会说 |
| **人工评审** | 什么都懂 | 慢、不可复现、随人波动。一块 30 器件的板子逐项核对手册要 20–40 分钟 |
| **通用 LLM 对话** | 懂手册、懂规格 | **拿不到工程真值**，只能靠用户截图描述；更不会改图，改完也没法验证 |

### 1.2 四类典型「ERC 查不出、但会炸」的隐患

| # | 隐患 | 为什么 ERC 放过 | 真实后果 |
| --- | --- | --- | --- |
| 1 | **跨电压域直连** | 5V 外设输出 → 3.3V MCU IO，电气连通，ERC 无异议 | IO 口被钳位二极管长期倒灌，数月后失效 |
| 2 | **开漏总线缺失上拉** | I2C 的 SDA/SCL 悬空时 ERC 只报「未连接引脚」warning | 总线完全不通，或随温漂间歇性通信失败 |
| 3 | **电容耐压裕量不足** | 5V 轨上放 6.3V 电容，参数合法 | 长期偏压 + 浪涌击穿，批量返修 |
| 4 | **关键芯片缺去耦** | 电源引脚确实接上了 VCC | 高速瞬态供不上电，随机复位、EMI 超标 |

这四类问题的共同点：**答案在器件手册里，不在网表里。**

### 1.3 解决方案

```text
┌──────────────────────────────────────────────────────────────────────┐
│                        LCE-SpecGuard Agent                           │
│                                                                      │
│   ① Read        ② Reason              ③ Act            ④ Verify     │
│  ┌────────┐   ┌──────────────┐   ┌──────────────┐   ┌────────────┐  │
│  │ 电气上下文 │──►│ 跨器件规格推理 │──►│ 原子化补丁    │──►│ ERC / DRC  │  │
│  │ 器件画像   │   │ 电压域 / 耐压 │   │ add_pullup   │   │ 闭环复验    │  │
│  │ 网络拓扑   │   │ 上拉 / 去耦   │   │ set_param    │   │ 明细解析    │  │
│  └────────┘   └──────────────┘   └──────────────┘   └────────────┘  │
│       ▲                                                     │        │
│       │              失败自动回滚（Snapshot & Rollback）      │        │
│       └─────────────────────────────────────────────────────┘        │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ lceda-pro invoke（唯一入口）
                                ▼
┌──────────────────────────────────────────────────────────────────────┐
│              嘉立创EDA专业版（运行中，CLI 无头会话）                     │
│   SCH_Source* / SCH_Primitive* / SCH_Drc / PCB_Primitive* / PCB_Drc   │
└──────────────────────────────────────────────────────────────────────┘
```

**三个关键设计原则**

1. **引擎给事实，模型给解释。** 确定性内核只负责「取真值、算几何、下补丁、跑复验」，
   规格冲突的**判定权交给模型**（因为答案在手册里，不在规则里）。
   但**修改的执行权收归内核**——模型只能声明「在 U1.SDA 上拉 4.7k 到 VCC」，
   具体搜库、算坐标、画线、放符号由内核确定性完成。

2. **改动必须可回滚。** 任何补丁失败，自动删除本次新建的全部图元，
   原理图要么全改，要么完全没动。绝不留半成品。

3. **上下文要省。** 原始 `sch_read` 输出 63 KB，压缩成电气上下文后 11.7 KB（**-81.5%**），
   同样的窗口能装下更多器件手册片段。

---

## 2. 目标验收表（3 个梯度测试 Case）

验收采用**梯度递进**：Case 1 证明「没问题时不误报」，Case 2 证明「有问题时抓得住还能修」，
Case 3 证明「复杂真实工程上依然成立且换模型也可复现」。

### Case 1 —— 基础合规基准板 · 零误报验证

| 项 | 内容 |
| --- | --- |
| **板卡定义** | 标准 3.3V MCU 最小系统（去耦齐全、上拉齐全）+ 标准 USB-C 供电板（CC1/CC2 各 5.1k 下拉、VBUS 耐压足够） |
| **目的** | 建立**零误报基线**：证明 Agent 在完全合规的工程上不会凭空造出问题 |
| **输入** | 源工程（经 CLI 提取的电气上下文） |
| **判定链路** | `extract_electrical_context` → 模型逐条比对器件手册规格 → 输出违例清单 |
| **通过条件（全部满足）** | ① **违例数 = 0**：4 类隐患逐项判定为「合规」<br>② **假阳性率 = 0**：不得把合法的 5V 容差 IO、已带上拉的 I2C 报成问题<br>③ 电气上下文完整：器件数 / 网络数 / 引脚数与源工程网表逐条相等<br>④ 上下文体积 ≤ 原始 `sch_read` 的 25% |
| **已知可用 API** | `sch_PrimitiveComponent.getAll` / `sch_SourcePin.getGeometry` / `sch_Netlist.getNetlist` |
| **当前状态** | 底座已打通（实测压缩率 **81.5%**，31 器件 / 109 引脚 / 25 网络全部无损保留）；基准板待建 |

### Case 2 —— 典型电气隐患注入板 · 检出与自动修复闭环

| 项 | 内容 |
| --- | --- |
| **板卡定义** | 以 Case 1 为基线，人为注入 **4 类跨手册电气隐患**（每类至少 1 处，位置已知作为标注真值） |
| **注入 ①** | **跨电压域直连**：5V 传感器/外设引脚直接连入 3.3V 非耐压 MCU IO |
| **注入 ②** | **开漏总线缺失上拉**：I2C (`SDA`/`SCL`) 或 USB-C `CC1`/`CC2` 悬空未接上拉/下拉电阻 |
| **注入 ③** | **电容耐压裕量不足**：5V/12V 电源轨上选用耐压仅 6.3V 或参数超限的滤波电容 |
| **注入 ④** | **关键芯片电源引脚缺失去耦电容** |
| **目的** | 证明 Agent **100% 检出并定位到具体引脚**，且能**自动补全上拉 / 替换器件参数**，复跑 ERC/网表核验通过 |
| **通过条件（全部满足）** | ① **检出率 = 100%**：4 类 N 处注入全部报出，无漏报<br>② **定位精度**：每条告警必须带 `(位号, 引脚号)` 或 `(x, y) mil`，与标注真值偏差 ≤ 1 mil<br>③ **假阳性率 = 0**<br>④ **自动修复成功率 = 100%**：`apply_schematic_patch` 执行后 ERC `errorCount == 0`，网表连通性符合预期<br>⑤ **原子性**：任一步失败必须完整回滚，回滚后工程与修复前**逐图元相等** |
| **已知可用 API** | `apply_schematic_patch`（`add_pullup` / `set_param` / `add_decoupling`）/ `erc_errors` / `pcb_import_changes` |
| **当前状态** | **`add_pullup` 已在 `sandbox_demo` 实测跑通**（见 §5），含自动回滚与网表级连通性验证 |

### Case 3 —— 复杂真实多模块工程 · 泛化与多模型横向评测

| 项 | 内容 |
| --- | --- |
| **板卡定义** | 以本地真实工程 `555呼吸灯板` 为主测试集（**31 器件 / 109 引脚 / 25 网络**，含 Type-C 充电管理、锂电保护、双 555 振荡电路），并扩展更复杂板卡 |
| **目的** | 证明真实拓扑下审查仍然准确，且**换模型结论可复现** |
| **通过条件（全部满足）** | ① 复杂拓扑下违例判定与人工标注一致率 ≥ 90%<br>② 修复成功率 ≥ 90%，且每次修复后 ERC `errorCount == 0`<br>③ 单板全流程（读取 + 推理 + 修复 + 复验）≤ 5 min<br>④ 同一 Case 在不同模型上的判定差异有据可查（不得出现「同一工程两个模型结论矛盾且都无法解释」） |
| **已知可用 API** | 全套底座；`555呼吸灯板` 读取实测 31/109/25 与网表逐条吻合 |
| **已知风险** | ① 部分器件手册信息不在 `otherProperty` 里，需模型外部知识兜底<br>② 多子部件符号（如 `EH` 引脚重复命名）需按 `pinNumber` 而非 `pinName` 索引 |

### 验收矩阵总览

| 维度 | Case 1 | Case 2 | Case 3 |
| --- | --- | --- | --- |
| 工程复杂度 | 低（最小系统） | 中（注入 4 类） | 高（真实多模块） |
| 核心指标 | 假阳性 = 0 | 检出 100% + 修复成功 + 定位 ≤ 1 mil | 准确率 ≥ 90% + 跨模型可复现 |
| 证明什么 | 不误报 | 不漏报、还能修 | 泛化且可复现 |

---

## 3. 多模型兼容性评测矩阵

> 成绩单由 `scripts/benchmark_models.py` 自动生成并回填，请勿手工编辑表格。
> 完整报告见 [`docs/model_compatibility_matrix.md`](docs/model_compatibility_matrix.md)。

<!-- BENCHMARK_MATRIX_START -->
## 成绩矩阵

| 厂商 | 模型 / 版本 | Case 1 零误报 | Case 2 检出率 | Case 2 误报 | 修复闭环 | Case 3 要点率 | Case 3 核心 | 耗时 | 状态 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| LCE-SpecGuard Oracle | 1.0.0 | PASS | 4/4 | 0 | PASS | 1/1 | 1/1 | 289.1s | ok |
| DeepSeek | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 |
| OpenAI | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 |
| Anthropic Claude | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 |
| Google Gemini | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 |
| 阿里云通义千问 Qwen | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 |
| 智谱 GLM | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 |
| 月之暗面 Kimi | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 |
| 字节豆包 Doubao | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 |
| MiniMax | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 |
| 零一万物 Yi | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 |
| 百川智能 Baichuan | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 |
| 阶跃星辰 StepFun | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 |
| 硅基流动 SiliconFlow | Qwen2.5-72B-Instruct | FAIL(5) | 4/4 | 0 | PASS | 1/6 | 1/1 | 668.6s | ok |
| OpenRouter 聚合 | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 |
| Ollama 本地部署 | qwen2.5:14b | 待测（服务未启动） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 未连接 |

**实测通过 2 家，待测 14 家。**

> 官方口径：只统计实测通过的厂商，同一家厂商只计一次，每家须注明模型名称及版本。
> 未配置密钥的厂商一律标注「待测（未配置密钥）」，**绝不伪造数据**。
<!-- BENCHMARK_MATRIX_END -->

**评测口径（所有模型一致）**

1. 只给模型 `lceda_extract_electrical_context` 的输出 + 器件手册片段，不给工程文件
2. 模型只能通过 `lceda_apply_schematic_patch` 修改，不允许直接操作编辑器
3. 判定真值由确定性内核给出（ERC 明细 + 网表比对），不由模型自评
4. 每模型每 Case 跑 3 次取中位数，记录完整 Prompt 与响应以便复核

---

## 4. 核心能力：两个高层工具

### 4.1 `extract_electrical_context()` —— 上下文压缩

把 `sch_read()` 的原始输出压成可直接塞进 Prompt 的电气画像。

**实测（`555呼吸灯板`）**：原始 **63,462 B** → 压缩 **11,718 B**（**-81.5%**），
31 器件 / 25 网络 / 109 引脚**全部保留**，丢弃的只是 `bodyBBox`/`direction`/`length` 等渲染噪声。

```json
{
  "summary": { "componentCount": 31, "netCount": 25, "pinCount": 109, "danglingPinCount": 11 },
  "components": [
    { "designator": "R1", "name": "0603WAF5101T5E", "value": "5.1kΩ", "footprint": "R0603",
      "pins": [ { "pinNumber": "1", "pinName": "1", "net": "CC1" },
                { "pinNumber": "2", "pinName": "2", "net": "GND" } ] }
  ],
  "nets": [
    { "net": "GND", "pinCount": 22,
      "pins": ["J1.A1B12", "J1.B1A12", "R1.2", "U1.1", "C1.2", "..."],
      "designators": ["J1", "R1", "R2", "U4", "..."] }
  ]
}
```

### 4.2 `apply_schematic_patch(operations)` —— 原子化修复

```python
ops = [
    # 在 U1.SDA 上外延引线并补 4.7k 上拉到 VCC
    {"op": "add_pullup", "at": "U1.SDA", "to": "VCC", "value": "4.7k"},
    # 把耐压不足的电容换成 16V 版本
    {"op": "set_param", "designator": "C5",
     "properties": {"Value": "100nF", "Voltage Rating": "16V"}},
    # 给芯片电源脚补去耦电容到地
    {"op": "add_decoupling", "at": "U1.VDD", "to": "GND", "value": "100nF"},
]
result = tk.apply_schematic_patch(ops)
```

**内置保障**

| 机制 | 说明 |
| --- | --- |
| `dry_run=True` | 只做前置解析（搜库、取引脚坐标），不写任何图元 |
| `rollback_after_verify=True` | 执行 → 复验 → 自动回滚 → 再复验，用于取证与演示 |
| 自动回滚 | 任一操作失败，删除本次新建的**全部**图元（标签→符号→导线→器件） |
| 双等待屏障 | 每个写操作内部都走 `waitForPersistReady` + `waitForAllDocsConsistent` |
| 网表级验证 | 回滚**之前**先抓网表，确保能证明补丁真的接上了 |
| ERC 明细解析 | 过滤 `fatalError`/`error`，不信 `strict=true` 的布尔门禁 |

---

## 5. 实测证据：`add_pullup` 闭环

在 `tests/sandbox_demo` 上执行「引脚外延 → 上拉电阻 → 接 VCC → 复验 → 回滚」全链路：

```text
[OK] 14_pin_geometry     锚点 R901.1 -> (580,400) side=left net=AGENT_SDA   ← 只信 getGeometry
[OK] 23_sch_add_wire     引线 (580,400) -> (540,400)
[OK] 22_sch_add_component 电阻 R902 近端 pin2(540,400) 远端 pin1(500,400)   ← 近端精确落点
[OK] 23_sch_add_wire     引线 (500,400) -> (460,400)
[OK] 25_sch_add_net_flag 电源符号 VCC @ (460,400)
[OK] 02_barriers         persist=[] consistent=True                        ← 双等待屏障
[OK] 40_erc_check        error=0 warn=3
[OK] 38_pcb_import_changes ok=true

补丁后网络：AGENT_SDA = ["R901.1", "R902.2"]    ← 上拉电阻真的接上了
            VCC       = ["R902.1"]

回滚：{"netFlags": 1, "components": 1}          ← 自动回滚，工程回到干净基线
```

**三次踩坑与修正（已固化为实现约束）**

| 现象 | 根因 | 修正 |
| --- | --- | --- |
| 电阻放上去但网表不通 | `sch_add_component` 的 x/y 是**锚点（中心）**不是引脚连接点，直接放会偏出半个身位 | 按引脚半间距 `PIN_HALF_SPAN=20` 反算中心，保证近端引脚精确落在引线端点 |
| 引线独立成 `$1Nxx` 网络 | Source 写入是**字面量**的，导线 `net` 留空不会自动继承 | 显式传锚点引脚已有的网络名 |
| 回读看到的是回滚后状态 | 回滚发生在补丁内部，早于外部回读 | 补丁在回滚**之前**先抓一份网表随结果返回 |

---

## 6. MCP Server

标准 MCP 协议（stdio），**20 个工具**，Claude Code / Codex / DSH / 自研 Agent 均可直接挂载。

```json
{
  "mcpServers": {
    "lce-specguard": {
      "command": "python",
      "args": ["-m", "lce_specguard.mcp_server"],
      "env": { "PYTHONPATH": "D:/AI/PCB/src" }
    }
  }
}
```

```powershell
python scripts/mcp_selfcheck.py            # 协议层自检（不拉起编辑器）
python scripts/mcp_selfcheck.py --live     # 额外跑一次真实工具调用
```

> **版本适配提醒**：本机 MCP SDK 是 **2.x**，`mcp.server.fastmcp.FastMCP` 已更名为
> `mcp.server.mcpserver.MCPServer`。网上多数教程仍是 v1 写法，照抄会 `ModuleNotFoundError`。
> 本实现直接用 lowlevel `Server` 注册 `tools/list` / `tools/call`，
> **原样下发手写 schema**，避免高层封装把工具契约包成 `{"arguments": {...}}`。

---

## 7. 目录结构

```text
.
├── src/lce_specguard/              核心底座（任何模型都调这一层）
│   ├── __init__.py                 包导出
│   ├── cli_bridge.py               LcedaCli：CLI 桥接（doctor/open/invoke/close）
│   ├── js_ops.py                   在编辑器内执行的 JS 片段（可审计）
│   ├── toolkit.py                  AgentToolkit：全部读写/复验/回滚工具
│   ├── graph.py                    Electrical Graph Builder：电气上下文压缩
│   ├── patch.py                    PatchExecutor：原子补丁 + Snapshot/Rollback
│   ├── schemas.py                  20 个 MCP 工具定义
│   └── mcp_server.py               标准 MCP Server（stdio）
├── scripts/
│   ├── probe_agent_loop.py         闭环探测器（薄封装，复用 src 底座）
│   ├── verify_patch_loop.py        add_pullup 闭环实测取证
│   ├── mcp_selfcheck.py            MCP 协议自检
│   ├── probe_pcb_and_export.py     PCB 真值提取 + 生产包导出探测
│   └── smoke_test.py               CLI + Source API 冒烟测试
├── docs/
│   ├── agent_cli_capabilities.md   Agent 驱动 API 能力手册
│   ├── api_probe_notes.md          PCB / 导出 API 实测笔记
│   └── mcp_tools.generated.json    MCP 工具定义（脚本导出）
└── tests/sandbox_demo/             空白测试工程（结构副本）
```

---

## 8. 快速开始

```powershell
# 0. 确认客户端在运行（必须人工启动，Agent 不得自行拉起）
& 'D:\lceda-pro\lceda-pro.exe' doctor

# 1. 闭环探测（读 -> 改 -> 验 -> 回滚）
python scripts/probe_agent_loop.py

# 2. 只读探测真实工程
python scripts/probe_agent_loop.py --project "555呼吸灯板" --read-only

# 3. 补丁闭环取证
python scripts\verify_patch_loop.py --rollback

# 4. MCP 自检
python scripts/mcp_selfcheck.py --live

# 5. 导出 MCP 工具定义
python scripts/probe_agent_loop.py --emit-mcp-schema
```

---

## 9. 四条工程红线

所有实现严格遵守，且由 `src/lce_specguard` 统一强制（不依赖调用方自觉）：

1. **严禁直接读写磁盘 `.eprj3`。** 一切工程数据经 `lceda-pro invoke` 从编辑器 API 取得。
   磁盘文件是双向同步的，并发读写会损坏工程，且解析结果不是编辑器认可的真值。

2. **open 后必须让出宏任务轮询。** 禁止无 `sleep` 的 `while` 死循环——
   实测紧循环会把工程加载任务**饿死**，90 秒后 `getCurrentProjectInfo()` 仍是 `undefined`；
   每轮 `await sleep(400)` 后 3.6–4.9 秒即可就绪。

3. **写入后必须双等待屏障。** `waitForPersistReady`（落盘）+ `waitForAllDocsConsistent`（拓扑刷新）。
   两者独立，按后续依赖择一或先后调用。**读取前**也要等屏障，否则读到旧快照会误判写入失败。

4. **引脚坐标只信 `SCH_SourcePin.getGeometry()`。** 绝不自行推算。
   另：网络符号字段名是 `type`（不是 `netFlagType`）；删除顺序严格为「标签/符号 → 导线 → 器件」。

5. **ERC 判定必须解析明细。** `strict=true` 下 warning 也会让布尔门禁为 `false`——
   实测 `555呼吸灯板` 基线就是「门禁 false 但 0 个 error」。
   Agent 必须看 `errorCount`，不能看 `gatePassed`。

---

## 10. 底层工程底座与已验证 CLI 能力边界

> 本项目的技术底座是前序阶段对嘉立创EDA专业版 CLI 的完整探测成果。
> 这些能力现在直接支撑 SpecGuard 的「读取 → 修复 → 复验」链路。

### 10.1 已验证可用的 CLI / API 能力

| 能力 | 结论 |
| --- | --- |
| 原理图读取（器件 / 引脚几何 / 网表） | ✅ `sch_PrimitiveComponent.getAll` + `sch_SourcePin.getGeometry` + `sch_Netlist.getNetlist` |
| 原理图写入（改参数 / 放器件 / 导线 / 网络标签 / 网络符号） | ✅ Source API，异步写入 + 双屏障 |
| PCB 读取（器件 / 焊盘 / 走线 / 过孔 / 板框 / 网络） | ✅ `pcb_Primitive*` + `findPrimitives({layers:[11]})` |
| PCB 写入（放器件 / 移器件 / 移丝印 / 建走线 / 改线宽） | ✅ 画布 API（beta） |
| 原理图 ERC | ✅ `sch_Drc.check(strict, ui, verbose)`，返回结构化明细 |
| PCB DRC | ✅ `pcb_Drc.check` + `checkDetailed`，含分组与坐标定位 |
| 区域查询 | ✅ `getPrimitivesInRegion`（区域内确有图元时命中） |
| Gerber / 钻孔 / 板框 / 阻焊 / 丝印 / 钢网 | ✅ 一键导出 ZIP，15 个文件 |
| 坐标文件 CPL（CSV / XLSX，mm / mil） | ✅ UTF-16LE + TAB，无扩展名 |
| BOM（CSV / XLSX） | ✅ 可用 |
| 网表导出（JLCEDA / Protel2 / DISA / DSNET / Allegro / PADS） | ✅ 六种可用 |
| IPC-D-356A 测试点文件 | ✅ 可作焊盘坐标第二真值源 |

### 10.2 已证伪 / 受限的 API

| 能力 | 现象 | 应对 |
| --- | --- | --- |
| `sch_SourceDrc.check` | 运行时「尚未实现」 | 用画布 `sch_Drc.check` |
| `sch_SourceNet.getConnections` | 「尚未实现」 | 用 `sch_Netlist.getNetlist` |
| `sch_SourceNetlist.getNetlistInRegion` | 「尚未实现」 | 取全量后本地过滤 |
| `sch_Net.getAllNets` 系列 | 恒返回 `[]`（alpha 空实现） | 从网表 `pinInfoMap` 自聚网络 |
| PCB 侧 Source API | 运行时全部 `undefined` | 只能走画布 API + 文档屏障 |
| `PCB_PrimitiveLine.create` | `doc api` 写对象，运行时是 **8 个位置参数** | 一律位置参数 |
| `sch_SourcePrimitiveComponent.addNetFlag` | 传 `netFlagType` 报错 | 字段名是 `type` |
| `pcb_Primitive.findPrimitives` | 裸调用报 `INVALID_PARAM` | 传 `locked:false` 当万能条件 |
| `lib_Footprint.getGeometry` | 传工程 UUID 抛错 | 必须传 `'project'` 或系统库 UUID |
| `getGerberFile` 的 `layers` | 非空即静默返回 `undefined` | 只能整包导出后筛层 |
| `getManufactureData` / DFM | 仅私有化部署 | 逐 API 取 `File` 再落盘 |

完整清单见 [`docs/agent_cli_capabilities.md`](docs/agent_cli_capabilities.md) 与 [`docs/api_probe_notes.md`](docs/api_probe_notes.md)。

---

## 11. 路线图

| 阶段 | 内容 | 状态 |
| --- | --- | --- |
| M0 | CLI 环境 + Source API 连通性 + 等待屏障 | ✅ 完成 |
| M1 | PCB 真值提取 + 生产包导出能力探测 | ✅ 完成 |
| M2 | Agent 闭环探测（读 → 改 → 验）+ 工具函数层 | ✅ 完成 |
| M3 | **核心底座 `src/lce_specguard/` + 电气图构建器 + MCP Server** | ✅ **完成（本次）** |
| M4 | Case 1 基准板（零误报验证） | ⬜ 待做 |
| M5 | Case 2 缺陷注入器 + 4 类隐患检出与自动修复 | ⬜ 待做 |
| M6 | Case 3 真实工程泛化 + 多模型横向评测 | ⬜ 待做 |

---

## 12. 参考

- 官方 Skill 仓库：<https://github.com/easyeda/easyeda-cli-skill>
- 嘉立创EDA专业版：<https://lceda.cn>
- 能力手册：[`docs/agent_cli_capabilities.md`](docs/agent_cli_capabilities.md)
- API 实测笔记：[`docs/api_probe_notes.md`](docs/api_probe_notes.md)
