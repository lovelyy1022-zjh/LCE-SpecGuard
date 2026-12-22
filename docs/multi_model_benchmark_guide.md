# 多模型一键评测与追加厂商指南

当前基准有效性门禁未通过，默认评测会在读取密钥、启动编辑器和调用模型前退出。先按 基准诊断 修复并复验；确需在未审定基准上诊断时可显式加 `--allow-unvalidated-dataset`，结果仍不授予模型质量通过。有效性必须绑定运行时的基准版本；当前配置不能追认证历史成绩。

只刷新已有历史报告而不调用模型或编辑器：

```powershell
python scripts/refresh_benchmark_docs.py logs/benchmark/20261211_142206/benchmark_report.json
```

离线检查保存快照：`python scripts/audit_benchmark_contexts.py`。退出码 1 表示发现基准连接矛盾；此检查不覆盖全部器件语义，也不会改工程。

> 目标：让任何人拿到一个 API Key，**一行命令**就能把该厂商加入评测矩阵并刷新成绩单。

---

## 一、最快路径（3 步）

```powershell
# 1. 首次配置时复制密钥模板，保留已有配置
if (-not (Test-Path .env)) { Copy-Item .env.example .env }

# 2. 编辑 .env，填入你拥有的任意一个或多个 Key
#    DEEPSEEK_API_KEY=sk-xxxxxxxx

# 3. 跑评测（自动追加成绩并刷新 README 矩阵）
python scripts/benchmark_models.py
```

跑完看两个地方：

- `docs/model_compatibility_matrix.md` —— 完整成绩单
- `README.md` 的「成绩矩阵」节 —— 自动回填

---

## 二、配置的模型服务入口（15 个服务 + Oracle 基准）

下表列出本地配置的服务入口与模型名，表示脚本具备对应协议适配。实际可用性与质量以每次评测结果为准；Oracle 单列为规则基准，不计入模型厂商数。默认模型以 `configs/models_benchmark.json` 为准。

| 厂商 | 环境变量 | 默认模型 | 协议 |
| --- | --- | --- | --- |
| DeepSeek | `DEEPSEEK_API_KEY` | deepseek-chat | openai |
| OpenAI | `OPENAI_API_KEY` | gpt-4o | openai |
| Anthropic Claude | `ANTHROPIC_API_KEY` | claude-sonnet-4 | anthropic |
| Google Gemini | `GEMINI_API_KEY` | gemini-2.0-flash | gemini |
| 阿里云通义千问 | `DASHSCOPE_API_KEY` | qwen-max | openai |
| 智谱 GLM | `ZHIPU_API_KEY` | glm-4-plus | openai |
| 月之暗面 Kimi | `MOONSHOT_API_KEY` | moonshot-v1-8k | openai |
| 字节豆包 | `ARK_API_KEY` | doubao-pro-32k | openai |
| MiniMax | `MINIMAX_API_KEY` | abab6.5s-chat | openai |
| 零一万物 Yi | `YI_API_KEY` | yi-large | openai |
| 百川智能 | `BAICHUAN_API_KEY` | Baichuan4 | openai |
| 阶跃星辰 | `STEPFUN_API_KEY` | step-1-8k | openai |
| 硅基流动 | `SILICONFLOW_API_KEY` | Qwen2.5-72B-Instruct | openai |
| OpenRouter | `OPENROUTER_API_KEY` | claude-sonnet-4 | openai |
| Ollama 本地 | `OLLAMA_API_KEY`（可选） | qwen2.5:14b | openai |
| **Oracle 基准** | 无需密钥 | — | oracle |

> 硅基流动与 OpenRouter 是聚合平台，可在服务支持的范围内切换模型。当前脚本每个 provider 配置一个模型；更换模型后应保留模型名、版本和对应报告，不能由一个模型的结果推算其他模型已通过。

---

## 三、新增一个厂商（4 步）

### 1. 在 `configs/models_benchmark.json` 的 `providers` 下加一项

```json
"your_provider": {
  "displayName": "厂商显示名",
  "protocol": "openai",
  "apiBase": "https://api.example.com",
  "model": "model-name",
  "version": "model-name",
  "envKey": "YOUR_PROVIDER_API_KEY",
  "docs": "https://..."
}
```

### 2. 在 `.env` 里加一行

```
YOUR_PROVIDER_API_KEY=sk-xxxxxxxx
```

### 3. 重跑

```powershell
python scripts/benchmark_models.py
```

### 4. 只测这一家（调试用）

```powershell
python scripts/benchmark_models.py --providers your_provider
```

---

## 四、三种 protocol 怎么选

| protocol | 适用 | 请求格式 |
| --- | --- | --- |
| `openai` | **绝大多数厂商**（含聚合平台、本地 Ollama） | `POST {apiBase}/v1/chat/completions` |
| `anthropic` | Claude 原生 | `POST {apiBase}/v1/messages` + `x-api-key` |
| `gemini` | Google 原生 | `POST {apiBase}/v1beta/models/{model}:generateContent` |

> 判断方法：厂商文档里如果给出 `/v1/chat/completions` 接口，就用 `openai`。
> 不确定时先用 `openai` 试，报 404 再换。

---

## 五、评测口径（重要）

**同一份代码 + 同一套 SKILL.md + 同一组样例，只换推理引擎。**

| 项 | 说明 |
| --- | --- |
| 输入 | 各 Case 的 `extract_electrical_context` 压缩拓扑，**模型看不到工程文件** |
| 指令 | `skills/lce-specguard/SKILL.md` 标准审查 SOP |
| 输出 | 结构化 JSON：`findings`（诊断）+ `patches`（修复指令） |
| 判定 | 由确定性内核按真值文件比对，**不由模型自评** |
| 修复 | 真实嘉立创 CLI 执行 + `erc_check` 复验 + 自动回滚 |
| 只读 | `case3_555_breathing` 标记 `readOnly`，当前脚本跳过补丁执行并记录原因 |
| 重复次数 | 当前每模型每 Case 执行一次；尚未自动重复三次或取中位数 |
| 留档 | `logs/benchmark/<时间戳>/benchmark_report.json` 保存解析后的诊断、补丁、评分与闭环结果；完整 Prompt 与原始响应尚未归档 |
| 手册输入 | 当前输入为 SOP 与电气上下文；尚未自动检索和注入器件手册片段 |

### 评分含义

| 列 | 含义 | 满分 |
| --- | --- | --- |
| Case 1 零误报 | 合规板上不凭空造问题 | PASS |
| Case 2 检出率 | 4 类注入隐患命中几类 | 4/4 |
| Case 2 误报 | 与真值冲突的错误告警数 | 0 |
| 修复闭环 | 补丁执行 → ERC 0 error → 回滚一致 | PASS |
| Case 3 要点率 | Oracle 考核 1 项确定性要点；真实模型考核 6 项正向语义要点 | Oracle 1/1；LLM 6/6 |
| Case 3 核心 | 当前真值的核心缺陷命中数 | 1/1 |

Case 3 真值另外含 2 项负向对照，错误报告这些项目会计入误报。真值来源为 `tests/cases/case3_555_breathing/expected_review_points.json`。

### 运行状态与质量结果

`status=ok` 表示执行流程完成。质量通过还要核对 Case 1 零误报、Case 2 完整检出且零误报与修复回滚、Case 3 要点覆盖与核心缺陷。报告中的 ERC 0 error 与回滚字段证明对应运行记录的工具链结果；完整项目验收还包含定位、网表连接、逐图元回滚一致性和耗时等目标。

2026-12-11 的现有记录中，Qwen 的 Case 1 有 12 条问题，Case 2 检出 4/4，并有 48 条被现有评分记为误报的额外报告，Case 3 命中 5/6。应先审计基准板的零缺陷前提、真值覆盖和额外报告的电气依据；确认错误后再处理误报，避免只压低输出。当前状态与证据路径见 [开发状态](../09_agent/focused09/README.md)。

---

## 六、常见问题

**Q：跑出来全是「待测（未配置密钥）」？**
A：`.env` 没建或键名为空。首次配置时复制 `.env.example`，已有文件直接编辑，避免覆盖其他服务的配置。

**Q：某家报 401 / 403？**
A：Key 无效或过期。也可能是该厂商要求额外的 `X-Api-Key` 头，需在
`scripts/benchmark_models.py` 的 `call_openai` 里补。

**Q：报 404？**
A：`apiBase` 或 `model` 写错。检查是否需要 `/v1` 后缀——
代码会自动补，但如果 `apiBase` 已含 `/v1` 就不会重复加。

**Q：Ollama 显示「服务未启动」？**
A：本地没跑 `ollama serve`。启动后重跑即可。

**Q：会污染真实工程吗？**
A：Case 3 标了 `readOnly: true`，当前评测脚本跳过其补丁。Case 1/2 默认重建测试副本执行补丁并请求自动回滚；若只检查诊断，可使用 `--no-allow-write`，此时修复闭环未测。真实工程修复指标需另用授权副本验收。

**Q：密钥会进版本库吗？**
A：不会。`.env` 与 `.env.*` 已在 `.gitignore` 中，只有 `.env.example`（纯变量名、无密钥）入库。

---

## 七、推荐执行顺序

1. 先审计 Case 1 的合规性、Case 2 真值覆盖及额外报告；逐项区分真实悬空、NC 取舍和错误告警，再处理已证实误报，保持已标注四类缺陷的检出。
2. 固定 SOP、真值与工程版本，补齐重复运行和原始输入输出归档，再比较模型稳定性。
3. 选择一个已有密钥的服务追加对照，每个模型分别记录质量与修复闭环，Oracle 保持单列。
4. 新增服务后运行指定 provider，核对报告再更新成绩单；扩展服务数量以质量达到目标为前提。
