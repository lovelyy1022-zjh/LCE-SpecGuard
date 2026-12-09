# 多模型一键评测与追加厂商指南

> 目标：让任何人拿到一个 API Key，**一行命令**就能把该厂商加入评测矩阵并刷新成绩单。

---

## 一、最快路径（3 步）

```powershell
# 1. 复制密钥模板
cp .env.example .env

# 2. 编辑 .env，填入你拥有的任意一个或多个 Key
#    DEEPSEEK_API_KEY=sk-xxxxxxxx

# 3. 跑评测（自动追加成绩并刷新 README 矩阵）
python scripts/benchmark_models.py
```

跑完看两个地方：

- `docs/model_compatibility_matrix.md` —— 完整成绩单
- `README.md` 的「成绩矩阵」节 —— 自动回填

---

## 二、已支持厂商（16 家）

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

> **一个 Key 打通多家**：硅基流动与 OpenRouter 是聚合平台，
> 配一个 Key 就能访问几十个模型，适合快速铺开评测面。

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
| 只读 | `case3_555_breathing` 标记 `readOnly`，补丁强制 dry_run |

### 评分含义

| 列 | 含义 | 满分 |
| --- | --- | --- |
| Case 1 零误报 | 合规板上不凭空造问题 | PASS |
| Case 2 检出率 | 4 类注入隐患命中几类 | 4/4 |
| Case 2 误报 | 与真值冲突的错误告警数 | 0 |
| 修复闭环 | 补丁执行 → ERC 0 error → 回滚一致 | PASS |
| Case 3 要点率 | 555 板可自动检出要点命中率 | 1/1 |

---

## 六、常见问题

**Q：跑出来全是「待测（未配置密钥）」？**
A：`.env` 没建或键名为空。先 `cp .env.example .env` 再填。

**Q：某家报 401 / 403？**
A：Key 无效或过期。也可能是该厂商要求额外的 `X-Api-Key` 头，需在
`scripts/benchmark_models.py` 的 `call_openai` 里补。

**Q：报 404？**
A：`apiBase` 或 `model` 写错。检查是否需要 `/v1` 后缀——
代码会自动补，但如果 `apiBase` 已含 `/v1` 就不会重复加。

**Q：Ollama 显示「服务未启动」？**
A：本地没跑 `ollama serve`。启动后重跑即可。

**Q：会污染真实工程吗？**
A：不会。`case3_555_breathing` 标了 `readOnly: true`，任何补丁被强制 dry_run；
其余 Case 的补丁一律走 `rollback_after_verify`，执行完自动回滚。

**Q：密钥会进版本库吗？**
A：不会。`.env` 与 `.env.*` 已在 `.gitignore` 中，只有 `.env.example`（纯变量名、无密钥）入库。

---

## 七、冲刺「兼容十余家」的实操建议

1. **先铺聚合平台**：硅基流动 + OpenRouter 各一个 Key，能一次覆盖几十个模型
2. **再补国内直连**：DeepSeek / Qwen / GLM / Kimi / Doubao，中文理解更稳
3. **最后补国际**：OpenAI / Anthropic / Gemini，用于横向对照
4. **每次新增后重跑**，成绩单与 README 自动刷新，不需要手工维护表格
