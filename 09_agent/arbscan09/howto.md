# 复核和使用

在开发分支根目录执行。项目依赖及 [ngspice 配置](../inverse09/spice.md) 与上一轮一致。只查看脱敏结果时仅需 Python 标准库。

## 报告

```powershell
$d = "09_agent/arbscan09"
python -B -X utf8 "$d/recount_bench.py"
python -B -X utf8 "$d/view_bench.py" audit-arbscan.html
```

生成的离线页可按工程、位号、故障类型、误修与误拒筛选。复算器核对分组、去重位置、双图等价判定与实际放行之间的计数关系。对真实文件重新验算需使用本机封存目录。

## 单板检查

输入目录含 EAGLE XML 格式的 `board.sch` 和 `board.brd`。给每次运行指定未占用的输出目录，不能放在输入目录内。

```powershell
python -B -X utf8 "$d/audit_copy.py" damaged review-copy
python -B -X utf8 "$d/audit_copy.py" damaged reviewed-local --review local
```

默认离线。只有达到送验条件时，显式选用 `--review local` 才会调用本机 Ollama 的 Qwen3 4B。选用 `--review gpt` 会读取进程环境变量 `LCE_GPT_API_KEY`，向项目既有服务发送一份可能收费的修后电路投影。投影含器件、网络、位号、标称与候选空位，发送前应确认允许外发。服务失败时保留 `.started`，不得当作通过或自动重复发出。

`manual.json` 给出报警、建议、全板扫描、候选、逐项异议和审核结论。`transaction/joint/local` 和 `transaction/candidate` 按需生成。日常入口的 wholeBoardRelease 固定为 false。experimentalPass 仅代表实验策略，checkUntouched 给出未能独立确认标称的未改位号，reviewIssues 标记矛盾意见和按顺序抄录选项等风险。日常入口始终保留人工确认，输出目录可能含原始设计内容，请留在本地。对未选器件、敷铜、间距和真实器件工况仍须在编辑器中核查。

## 同一批原请求的断点恢复

只对本机既有的上轮封存目录使用。恢复器会比对全部 36 个问题的原始字节、上轮封存与本轮明确遭拒的单条尝试，拒绝自动重试未知状态的请求。原请求保持上轮格式，用来与上轮同组比较。新结构另算，禁止混为同组数据。以下默认均不触发付费。

```powershell
$old = "artifacts/independent09/main"
$w = "artifacts/arbscan09"
python -B -X utf8 "$d/resume_history.py" $old $w
python -B -X utf8 "$d/compact_review.py" $old "$w/compact-history"
python -B -X utf8 "$d/compare_history.py" $old $w
```

充值且确认可用后，给第一行恢复脚本追加 `--cap 1` 只试发一条，确认回执后按精确剩余数量追加 `--cap 35`。任何失败立即停止。全部完成后给 `compare_history.py` 追加 `--paid-receipts` 可独立读取回执、计算用量和验收，不再调用模型。新旧收据、拒绝标记、投影和修复副本全部隔离。

## 重放冻结实验

下列命令使用单独的新目录。在本机 Ollama 的 11439 端口提供固定摘要的 qwen3:4b。仅使用本机模型。输入筛查与独立取证详见[来源记录](sources.md)，复现之后这批工程继续列入排除范围。

```powershell
$w = "artifacts/reproduce-arbscan"
$r = "$w/main"
python -B -X utf8 "$d/fresh_arbscan.py" "$w/sources" --fetch
python -B -X utf8 "$d/batch_inputs.py" "$w/sources" $r
python -B -X utf8 "$d/batch_flow.py" lock $r
python -B -X utf8 "$d/grade_receipts.py" register $r
foreach ($phase in @("prepare","review","finish")) {
    python -B -X utf8 "$d/batch_flow.py" $phase $r
    if ($LASTEXITCODE -ne 0) { throw $phase }
}
python -B -X utf8 "$d/grade_receipts.py" grade $r
```

冻结后不能修改求解器、模型协议及评分逻辑。只有 `grade` 读取注入标签和原件。使用完整封存资料复算时请另存副本，避免覆盖原报告。新选板应合并 `fresh_arbscan.exclusions()`、[料号专项](evidence/README.md)和[原生专项](native/README.md)所列来源。


预检发现上游允许“已有提议但带阻断项”。原始评分脚本在这种情况下会因送审数与实收数不符而中止。解封前登记的 [实收口径](grade_receipts.py) 校验原评分脚本摘要，只将提议标记与无阻断项求交，逐案要求与送审表和复审记录相符。它在临时模块中应用这一处修改。原始评分脚本、报警、证据、判决、标签及等价性标准均保持原状。

[解封后诊断](diagnose_votes.py)使用本轮私有目录和发布的脱敏记录，命令为 `python -B -X utf8 09_agent/arbscan09/diagnose_votes.py artifacts/arbscan09/main`。逐条重建二审投影，复核回执及人工清单，保持冻结实验分数不变。
