# 操作回执、残留复核与模型对照

新增 [Sol 中等推理与独立验收回放](graph09/sol72.md)。本文其余内容记录上一轮 Luna 和 Qwen3 的操作方式。

本轮先用历史记录校验计分和操作结论。[GPT-6 Luna 和两档 Qwen3 的同组实测](graph09/luna72.md)已完成，覆盖 48 道图推理和 24 道缺件与多故障题。试跑使用官方 Chat Completions，关闭额外推理，输出上限 128 token。Windows 上访问官方端点时支持已有的本机回环代理，并校验目标服务器的 TLS 证书。参赛材料沿用原有版本。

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

[充电使能计分更正](graph09/ce_correction.md)后，graph09 的 24 对公开合成电路可以用于模型同题对照。每对只改变一个引脚。传感器地址、定时器输出和充电使能每类 8 对。程序在运行前核对原始输入、问题和标签摘要。每道题单独请求，只向服务商发送合成题面、输出格式和模型参数。答案留在本地计分。真实工程、编辑器和历史回答不参与请求。

### Windows 本地配置

双击 [configure_pcb_gpt.cmd](../scripts/configure_pcb_gpt.cmd)，核对服务商和计价后填写 HTTPS 基地址、模型 ID 和密钥。程序会自动追加 `/chat/completions`。保存时密钥使用 Windows DPAPI 加密，绑定当前用户、地址和模型。本地文件位于 `artifacts/gpt-local/config.json`，基地址和模型名为明文。该目录已排除在 Git 之外，已有配置不会被覆盖。配置工具不联网。

在仓库根目录使用 Windows PowerShell。以下两条只生成计划，不解密也不发送请求。

```powershell
./scripts/run_pcb_gpt.ps1 -Stage Probe
./scripts/run_pcb_gpt.ps1 -Stage Missing
```

1. 先核对服务商是否支持严格 JSON Schema、`max_completion_tokens`、返回模型名和 token 用量。确认计费后，给 Probe 命令显式加 `-SendRequests 2`，得到两题的本地结果目录。
2. 用 [probe_cost.py](graph09/probe_cost.py) 读取本次 graph 的 `report.json`。使用服务商给出的每百万输入与输出 token 的美元单价和实际倍率。工具按已记录用量估算总共 48 题的费用和剩余费用。中途失败时仅报告已知小计。预估无法限制扣费，以账单为准。
3. 用 `./scripts/run_pcb_gpt.ps1 -Stage Compare -ReuseProbe <两题目录>` 离线验证接续计划。确认费用后再加 `-SendRequests 46`。程序核对计划摘要、服务地址、型号、逐题文件、计分和用量，复用前两题。若接续条件不同则停止，不自动重发。两题试跑只用于检查兼容性与计费，完整报告按 48 题计，前两题只计一次。
4. [缺件与多故障开发题](witness09/missing_probe.md)单独运行。Missing 阶段发送需显式加 `-SendRequests 24`。12 题要求在已知位置和候选值下判断缺件取值是否唯一，12 题判断两处故障是否均恢复。这里测试电气约束推理，实板缺件定位和 EDA 操作需另行验证。

Windows 启动脚本每次显式发送会创建独立结果目录，重新发送会再次计费。完整模型对照的 `deltaPercentagePoints` 表示本次减更正后的 Qwen3 成绩，误报率差值越低越好。准确率分母 48，缺陷检出率、正常误报率、整对正确率分母各 24。未知按错计。服务异常时保留已完成项，未完成的整轮不计分。返回型号中途变化时立即停止。

### 直接使用 Python

以下命令只生成计划或读取已有报告。将费率占位符替换成实际价格。未设置密钥也能离线运行。

```sh
python -B -X utf8 09_agent/graph09/gpt_probe.py --pairs 24
python -B -X utf8 09_agent/graph09/gpt_probe.py --suite missing --pairs 12
python -B -X utf8 09_agent/graph09/probe_cost.py <report.json> --input-usd <输入价> --output-usd <输出价> --multiplier <倍率>
```

直接调用时使用进程环境变量 `LCE_GPT_API_KEY`，命令行不接收密钥。真实服务需明确传入 `--send --base <基地址> --model <型号> --cap <新增请求上限> --out <新目录>`。先做 `--pairs 1`，对照时用 `--pairs 24 --reuse-probe <两题目录>`。接续必须使用相同输出限制，默认每题最多 128 个输出 token。两阶段都禁止重定向与自动重试。独立泛化测试需另选新工程与新题目。

## 版本与验收

[ae9d244](https://github.com/lovelyy1022-zjh/LCE-SpecGuard/commit/ae9d244d7a4ce1a2778d33e18b82056c01b8e327) 保留原版回归环境。历史冻结清单、评分结果、测量入口的版本检查均保留。新版测试用[逐文件双版本指纹](../tests/cases/post_trial.py)核对历史和当前源码，另核验两个新增模块。该表仅供测试使用。历史测量入口遇到不同版本仍会拒绝执行。使用新计分规则复核已有回答请走 [rescore_ce.py](graph09/rescore_ce.py)。

```sh
python -B -X utf8 -m pytest -p no:cacheprovider -q -rs
```
