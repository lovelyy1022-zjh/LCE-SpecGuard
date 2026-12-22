# 多模型兼容性评测成绩单

> 自动生成于 2026-12-11T14:22:06，请勿手工编辑。重新生成：```python scripts/benchmark_models.py```
> 来源：`logs/benchmark/20261211_142206/benchmark_report.json`。本页由历史结果离线重渲染，未重新调用模型或 EDA。
> 原始诊断与评分保持不变；当前验收统计和基准有效性另列。


## 评测口径

**同一份代码 + 同一套 SKILL.md + 同一组样例，只换推理引擎。**

| 项 | 说明 |
| --- | --- |
| 输入 | 各 Case 的 ```extract_electrical_context``` 压缩拓扑（模型看不到工程文件） |
| 指令 | ```skills/lce-specguard/SKILL.md``` 标准审查 SOP |
| 输出协议 | 结构化 JSON：```findings```（缺陷诊断）+ ```patches```（修复指令） |
| 判定权 | 由确定性内核按真值文件比对，**不由模型自评** |
| 补丁执行检查 | 真实嘉立创 CLI ```apply_schematic_patch``` + ```erc_check``` + 自动回滚；ERC 为 0 不代表全部缺陷已修复 |
| 只读保护 | ```case3_555_breathing``` 标记 ```readOnly```，跳过补丁执行（未调用 dry_run） |
| Case 3 双轨 | Oracle 考核 1 项确定性要点；真实 LLM 考核 6 项正向语义要点，核心 1 项 |
| 记录检查通过条件 | Case 1 无 findings；Case 2 标注类别检出完整、当前评分未计额外报告且补丁执行/ERC/回滚检查通过；Case 3 要点覆盖 ≥90%、核心完整、负向对照零误报 |
| 证据边界 | 按现有标注评分；Case 2 为类别级命中，未验收引脚定位，侧效应类别被豁免计数，额外报告尚未逐条核实为物理误报；Case 3 为短语/语义锚点覆盖，不等于论断正确率。基准物理真值待审计 |
| 基准有效性门禁 | 未通过：历史基准快照存在电源/地脚错接或悬空及 CC 下拉未连接，须修复构建器、重建并复验后再审定模型质量。；未通过时不发布模型质量通过 |
| 运行证据绑定 | 模型质量通过还须记录运行时 validated=true 且非空 revision 与当前审计版本一致；历史记录缺少该证据不追认通过 |

## 成绩矩阵

| 厂商 / 基准 | 模型 / 版本 | Case 1 无 findings | Case 2 类别检出 | Case 2 额外报告（当前计数） | 补丁执行检查 | Case 3 要点覆盖 | Case 3 核心 | 耗时 | 运行状态 | 当前标注记录检查 | 模型质量验收 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| LCE-SpecGuard Oracle | 1.0.0 | PASS | 4/4 | 0 | PASS | 1/1 | 1/1 | 369.8s | ok | 通过 | 不适用（规则基准） |
| DeepSeek | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| OpenAI | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| Anthropic Claude | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| Google Gemini | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| 阿里云通义千问 Qwen | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| 智谱 GLM | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| 月之暗面 Kimi | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| 字节豆包 Doubao | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| MiniMax | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| 零一万物 Yi | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| 百川智能 Baichuan | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| 阶跃星辰 StepFun | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| 硅基流动 SiliconFlow | Qwen2.5-72B-Instruct | FAIL(12) | 4/4 | 48 | PASS | 5/6 | 1/1 | 696.2s | ok | 未通过 | 未通过 |
| OpenRouter 聚合 | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| Ollama 本地部署 | qwen2.5:14b | 待测（无法连接） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 未连接 | 未测 | 未测 |

**模型接入厂商已测 1 家：模型质量验收通过 0 家，未通过 1 家，不完整 0 家；未测 14 家。**
当前标注记录检查通过 0 家；基准有效性门禁未通过。
Oracle 确定性基准单列：通过（不计入模型厂商数）。

> 同一接入厂商只计一次；多版本任一完整记录通过才计该厂商通过。运行状态 ok 只表示流程结束。上述检查不构成全板安全或全部缺陷修复验收。
> 未配置密钥的厂商一律标注「待测（未配置密钥）」，**绝不伪造数据**。
- 硅基流动 SiliconFlow：case1_clean_mcu：补丁执行失败；Case 1：存在标注外报告；Case 2：当前评分计入额外报告；Case 3：要点识别率低于 90%；Case 3：负向对照报告与当前标注冲突。

## 复现命令

```powershell
# 1. 配置密钥（复制后填入任意一个或多个）
cp .env.example .env

# 2. 跑全部已配置厂商
python scripts/benchmark_models.py

# 3. 只跑确定性基准（无需任何密钥）
python scripts/benchmark_models.py --providers oracle

# 4. 指定厂商与用例
python scripts/benchmark_models.py --providers oracle,deepseek --cases case1,case2
```

## 测试样例与预期结果

| Case | 工程 | 规模 | 预期结果 |
| --- | --- | --- | --- |
| Case 1 | case1_clean_mcu | 11 器件 / 5 网络 | 零误报：违例数 = 0 |
| Case 2 | case2_injected | 10 器件 / 6 网络 | 检出 4/4 类隐患，零漏报零误报 |
| Case 3 | 555呼吸灯板（只读） | 31 器件 / 25 网络 | 6 项正向语义要点、2 项负向对照、1 项核心；Oracle 仅考核 1 项确定性要点 |

## 如何新增厂商

1. 在 ```configs/models_benchmark.json``` 的 ```providers``` 下加一项：

```json
"your_provider": {
  "displayName": "厂商显示名",
  "protocol": "openai",
  "apiBase": "https://api.example.com",
  "model": "model-name",
  "version": "model-name",
  "envKey": "YOUR_PROVIDER_API_KEY"
}
```

2. 在 ```.env``` 里加一行 ```YOUR_PROVIDER_API_KEY=sk-xxx```
3. 重跑 ```python scripts/benchmark_models.py``` —— 成绩单与 README 自动刷新

支持三种 ```protocol```：```openai```（绝大多数厂商兼容）、```anthropic```（Claude 原生）、```gemini```（Google 原生）。
