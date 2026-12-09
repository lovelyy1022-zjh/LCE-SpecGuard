---
name: lce-specguard
description: 面向嘉立创EDA专业版（JLCEDA Pro / EasyEDA Pro）的跨器件手册语义与电气安全裕量审查及自动修复工作流。当需要审查原理图中「ERC 查不出但会炸」的电气隐患（跨电压域直连、开漏总线缺上拉、无源器件耐压/功率降额不足、芯片电源脚缺去耦），或需要自动下发修复补丁并复验时使用。触发词：电气安全审查、跨电压域、缺上拉、耐压裕量、去耦电容、SpecGuard、原理图隐患、ERC 查不出。
version: 1.0.0
---

# LCE-SpecGuard 审查 SOP

## 这个 Skill 解决什么问题

嘉立创EDA 自带的 ERC 只查**连通性**：悬空、短路、重名网络。它**不看器件参数**。

于是四类隐患全部漏网，而这四类恰恰是批量返修的主因：

| 隐患 | 为什么 ERC 放过 | 后果 |
| --- | --- | --- |
| 跨电压域直连 | 5V 输出接 3.3V 非耐压 IO，电气上通 | IO 钳位二极管长期倒灌，数月后失效 |
| 开漏总线缺上拉 | 悬空时只报「未连接引脚」warning | 总线不通或间歇性失败 |
| 电容耐压不足 | 5V 轨放 6.3V 电容，参数合法 | 偏压+浪涌击穿 |
| 芯片缺去耦 | 电源脚确实接了 VCC | 瞬态供电不足，随机复位 |

**答案在器件手册里，不在网表里。** 所以本 Skill 的做法是：引擎给事实，模型给判断，内核执行修复。

## 可用工具

所有工具经 MCP 暴露，前缀 `lceda_`。核心两个：

| 工具 | 作用 |
| --- | --- |
| `lceda_extract_electrical_context` | 取压缩后的电气上下文：器件画像（位号/型号/Value/LCSC/MPN/封装/引脚网络）+ 网络拓扑表。比原始读取省约 80% Token |
| `lceda_apply_schematic_patch` | 下发原子化修复补丁，支持 `dryRun` 预演与 `rollbackAfterVerify` 取证 |

辅助：`lceda_erc_check`（解析明细）、`lceda_resolve_pin_anchor`（取引脚真实坐标）、`lceda_lib_search`（搜库）。

## 标准审查流程

### 第 1 步：建立电气上下文

```
lceda_extract_electrical_context(project="<工程名>", includeCoords=false)
```

得到形如：

```json
{
  "summary": { "componentCount": 31, "netCount": 25, "pinCount": 109 },
  "components": [
    { "designator": "R1", "name": "0603WAF5101T5E", "value": "5.1kΩ",
      "lcsc": "C23186", "footprint": "R0603",
      "pins": [ { "pinNumber": "1", "pinName": "1", "net": "CC1" },
                { "pinNumber": "2", "pinName": "2", "net": "GND" } ] }
  ],
  "nets": [
    { "net": "I2C_SCL", "pinCount": 3,
      "pins": ["U2.2", "U3.2", "R4.2"], "designators": ["U2","U3","R4"] }
  ]
}
```

> 纯电气推理用 `includeCoords=false`；需要判断几何邻近（如去耦电容是否就近）时才设 `true`。

### 第 2 步：逐项核查四类隐患

对每一项，**必须给出具体位号与引脚号**，不允许泛泛而谈。

#### ① 电源域电压匹配

对每个网络，检查其上所有器件的供电域是否一致：

- 找出网络两端器件的 `value` / `mpn`，判断各自工作电压
- **判据**：5V 输出 → 3.3V MCU 引脚，若该 MCU 引脚无 5V 耐压（手册 `VIN` 上限 = VDD+0.3V），即违规
- **例外**：网络上存在分压电阻对（两电阻串联到 GND）或电平转换芯片（如 TXS0108）则放行

#### ② 开漏总线 / CC 上下拉完整性

- 找 `I2C_SDA`、`I2C_SCL` 这类开漏总线
- **判据**：该网络上必须有电阻接到电源网络（3V3 / VCC / VBUS）
- USB-C 的 `CC1` / `CC2` 同理：必须有 5.1k 下拉到 GND（sink 侧）
- 缺任何一个即为违规，并指出缺的是哪个网络

#### ③ 无源器件耐压 / 功率降额

对每个电容，读取 `Voltage Rating` 属性，与其所在网络的电压比较：

| 网络电压 | 最低耐压要求（1.5x 降额） |
| --- | --- |
| 3.3V | ≥ 5V |
| 5V (VBUS) | ≥ 7.5V（推荐 10V 或 16V） |
| 12V | ≥ 18V（推荐 25V） |

电阻看功率：`Power(Watts)` 属性应 ≥ 实际功耗 2 倍。

#### ④ IC 电源脚去耦

对每个 IC 的电源引脚（VDD / VCC / AVDD），检查：

- **判据**：该引脚所在网络上，是否存在容值 10nF~1uF 的电容，且该电容另一端接 GND
- 缺则违规，指出哪个 IC 的哪个电源脚

### 第 3 步：下发修复补丁

只对**可自动修复**的缺陷动手：

| 缺陷 | 补丁 |
| --- | --- |
| 缺上拉 | `{"op":"add_pullup","at":"U2.2","to":"3V3","value":"4.7k"}` |
| 缺去耦 | `{"op":"add_decoupling","at":"U2.VDD","to":"GND","value":"100nF"}` |
| 耐压不足 | `{"op":"set_param","designator":"C1","properties":{"Value":"10uF","Voltage Rating":"16V"}}` |
| 缺导线 | `{"op":"add_wire","line":[[x1,y1],[x2,y2]],"net":"NET_NAME"}` |

**先预演再执行**：

```
lceda_apply_schematic_patch(project=..., operations=[...], dryRun=true)   # 确认能搜到料、能取到坐标
lceda_apply_schematic_patch(project=..., operations=[...])                # 真正执行
```

> 跨电压域直连通常需要加分压电阻网络或电平转换器，**不建议自动修复**——
> 应输出建议，由人工确认电路方案。强行自动加电阻可能引入新问题。

### 第 4 步：复验并输出报告

```
lceda_erc_check(project=...)
```

**判定红线**：看 `errorCount`，**不要看 `gatePassed`**。
`strict=true` 时 warning 也会让布尔门禁为 `false`，实测合规板就是「门禁 false 但 0 个 error」。

最终报告格式：

```markdown
| 位号 | 引脚 | 风险等级 | 问题 | 修复动作 | 复验状态 |
| --- | --- | --- | --- | --- | --- |
| U2 | PB0 | 高 | 5V 传感器直连非耐压 GPIO | 建议加分压电阻（未自动修） | — |
| — | I2C_SCL | 高 | 缺 4.7k 上拉 | add_pullup → R5 4.7k 到 3V3 | ✅ ERC 0 error |
| C1 | — | 中 | 耐压 6.3V < 5V×1.5 | set_param → 16V | ✅ ERC 0 error |
| U2 | VDD | 中 | 缺 100nF 去耦 | add_decoupling → C4 100nF | ✅ ERC 0 error |
```

## 硬性约束

1. **引脚坐标只信 `getGeometry()`**：绝不自行推算。补丁工具内部已保证，但手写 `add_wire` 时必须先 `lceda_resolve_pin_anchor`。
2. **ERC 看 errorCount**，不看 gatePassed。
3. **写入后必须双屏障**：`waitForPersistReady` + `waitForAllDocsConsistent`。工具内部已做，勿绕过。
4. **补丁失败会自动回滚**：任何一条操作失败，本次新建的全部图元都会被删除，原理图回到执行前状态。
5. **不直接读写磁盘 .eprj3**：一切经 CLI `invoke` 走编辑器 API。

## 常见陷阱

| 现象 | 原因 | 对策 |
| --- | --- | --- |
| `DUPLICATE_DESIGNATOR` | 上次探测残留了同号器件 | 先 `cleanup_probe_artifacts`，或换号段 |
| 电阻放上去网表不通 | `sch_add_component` 的 x/y 是**器件中心**，不是引脚连接点 | 用 `add_pullup`/`add_decoupling` 复合操作，内部已按 `PIN_HALF_SPAN=20` 反算 |
| 导线独立成 `$1Nxx` 网络 | Source 写入是字面量，`net` 留空不自动继承 | 显式传锚点引脚已有网络名 |
| `OVERLAPPIN` fatalError | 网络符号直接压在引脚上 | 先画引线，符号放引线末端 |
| 回读看到的是回滚后状态 | 回滚在补丁内部，早于外部回读 | 用补丁返回的 `netlistAfter`（已在回滚前抓取） |

## 参考

- 能力手册：`docs/agent_cli_capabilities.md`
- 底座源码：`src/lce_specguard/`
- 测试工程：`tests/cases/`（Case 1 零误报基准 / Case 2 四类缺陷注入）
