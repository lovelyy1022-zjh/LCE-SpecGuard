# 操作回执、残留复核与模型对照

本轮先用历史记录校验计分和操作结论。GPT 接口已做离线测试，尚无外部模型成绩。参赛材料沿用原有版本。

## 嘉立创 EDA 操作回执

07、08 审查流程把执行记录写入 `after_execution.json`，然后再向模型收集解释。每次只执行一次已审核的方案。模型超时或输出格式错误时，回执仍然保留，后续转人工复核。

- `modelFollowup` 保存模型原话。`followup.summary` 和 `operationReport.summary` 由程序根据实际写入数、ERC、复验、终态和恢复差异生成。
- `followup.decision` 保留模型意见，调用端使用 `operationReport.effectiveDecision`。只有复验通过、按策略撤销且恢复一致等证据完整，模型也请求结束，才结束本次演示。该状态不能授权下一次写入。
- 回放参赛实录时，记录确认已写入 1 项，ERC 为 0 个错误、23 条警告，恢复前后无差异。核对宿主开关后确认复验通过并按策略撤销。旧版单独的 `review.json` 没有保存开关时，报告将撤销原因保留为未知。模型否认写入或误解门禁的说法会进入冲突记录。

本地只读回放命令如下。原始记录含工程信息，输出请保留在本机。

```sh
python -B -X utf8 scripts/report08.py review --render path/to/review.json --out artifacts/review-check
```

## 多故障残留

[成对元件与电流上界复核](witness09/residual.md)用于筛选修复后仍可能存在的错值。在 102 份历史开发副本上，基础验收加新规则的提示数从 6/60 提高到 11/60，正确对照仍有 2/42 获提示或阻断。若叠加此前较宽松的 screen，提示从 21/60 提高到 24/60，对照仍有 10/42 获提示或阻断。默认保留基础验收，新规则只给出位号、关联器件和计算依据。两种统计都没有重跑自动修复。

## GPT 对照准备

先检查[充电使能计分更正](graph09/ce_correction.md)。对照复用 graph09 的 24 对公开合成电路，每对只改变一个引脚。题目为传感器地址、定时器输出和充电使能，每类 8 对。运行前核对原始输入、问题和标签摘要，提问只用原问题与输出格式，答案留在本地计分。每题独立请求，不读取真实工程、编辑器、密钥文件或封存的本机回复。

```sh
python -B -X utf8 09_agent/graph09/gpt_probe.py --pairs 1
python -B -X utf8 09_agent/graph09/gpt_probe.py --pairs 24
```

上面两条命令只生成计划，不会发送请求。使用本机进程环境变量 `LCE_GPT_API_KEY`，密钥不要放进命令行或代码。实际调用需确认服务支持 HTTPS 的 Chat Completions、严格 JSON Schema、`max_completion_tokens`、返回模型名和 token 用量。下面的示例使用占位域名，仅在已核对服务商、模型与费用后替换执行。

```sh
python -B -X utf8 09_agent/graph09/gpt_probe.py --base https://service.example/v1 --model MODEL_ID --pairs 1 --cap 2 --limit 128 --out artifacts/gpt-probe-01 --send
```

- 先用 1 对检查兼容性和计费。确认后再用新目录、24 对、48 次上限做同组对照。两轮独立计费，完整轮会再次询问试跑的两题。请求数和单次输出 token 有上限，美元费用按服务商实际计价核对。
- `--base` 填 API 基地址，程序追加 `/chat/completions`。拒绝重定向、覆盖旧目录及自动重试。服务返回模型名、用量或答案异常就停止。报告保存请求模型名和服务返回的型号，别名对应的实际部署需向服务商核实。
- 完整 48 题才计算 `deltaPercentagePoints`，按本次减更正后的 Qwen3 基线计算百分点差。误报率差值越低越好。准确率分母为 48，缺陷检出率、正常误报率、整对正确率分母各为 24。未知回答算错。服务异常导致整轮未完成时，报告保留已完成项，不给该轮成绩。
- 本组用于同题回归。独立泛化测试仍需另外冻结新工程和新题目。

## 版本与验收

[ae9d244](https://github.com/lovelyy1022-zjh/LCE-SpecGuard/commit/ae9d244d7a4ce1a2778d33e18b82056c01b8e327) 保留原版回归环境。历史冻结清单、评分结果、测量入口的版本检查均保留。新版测试用[逐文件双版本指纹](../tests/cases/post_trial.py)核对历史和当前源码，另核验两个新增模块。该表仅供测试使用。历史测量入口遇到不同版本仍会拒绝执行。使用新计分规则复核已有回答请走 [rescore_ce.py](graph09/rescore_ce.py)。

```sh
python -B -X utf8 -m pytest -p no:cacheprovider -q -rs
```
