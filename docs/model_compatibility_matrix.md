# 多模型兼容性评测成绩单

> 自动生成于 2026-12-10 21:56:00，请勿手工编辑。重新生成：```python scripts/benchmark_models.py```

## 评测口径

**同一份代码 + 同一套 SKILL.md + 同一组样例，只换推理引擎。**

| 项 | 说明 |
| --- | --- |
| 输入 | 各 Case 的 ```extract_electrical_context``` 压缩拓扑（模型看不到工程文件） |
| 指令 | ```skills/lce-specguard/SKILL.md``` 标准审查 SOP |
| 输出协议 | 结构化 JSON：```findings```（缺陷诊断）+ ```patches```（修复指令） |
| 判定权 | 由确定性内核按真值文件比对，**不由模型自评** |
| 修复执行 | 真实嘉立创 CLI ```apply_schematic_patch``` + ```erc_check``` + 自动回滚 |
| 只读保护 | ```case3_555_breathing``` 标记 ```readOnly```，任何补丁强制 dry_run |
| Case 3 双轨 | Oracle 只考核确定性项（C3-02，1/1）；真实 LLM 考核全部 6 项正向语义要点 |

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
| Case 3 | 555呼吸灯板（只读） | 31 器件 / 25 网络 | 8 个审查要点，核心缺陷 2/2 |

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
