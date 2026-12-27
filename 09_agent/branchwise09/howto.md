# 本机复核与分阶段复跑

## 自有工程的器件级离线复查

使用已安装项目依赖的 Python，从仓库根目录运行。每个输入目录包含 EAGLE XML 格式的 `board.sch` 和 `board.brd`。以下命令可独立使用。

```powershell
$d = "09_agent/branchwise09"
python -B -X utf8 "$d/view_check.py" damaged
python -B -X utf8 "$d/view_check.py" damaged --candidate repaired --edit open:R3.1 --edit value:C1
python -B -X utf8 "$d/view_check.py" damaged --preview new-copy
```

第一条扫描残留、独立定值冲突和反事实响应。第二条要求声明每一处改动，`open` 指焊盘接点，`value` 指 PCB 单侧值，`common` 指两侧同步改值，`lost` 指新增器件。检查 `individual`、`nominalConflicts`、`remaining`、`unmodified.alerts` 和 `counterfactual.veto`。仅有修改检查通过的记录仍需复核设计意图。

最后一条只对有独立排他依据的标称冲突尝试生成新副本。目标目录必须不存在。检查 `previewWritten` 和 `stops` 判断是否生成。离线模式不调用 GPT，缺少模型区间时部分支路规则无法触发。所有结果保留人工审批，原文件不变。

在仓库根目录使用 PowerShell。以下命令逐条执行，只有上一条成功才继续。已发布结果可直接离线复核。重新跑模型会发送匿名电路投影并产生费用，模型版本变化可能影响新结果。

## 1. 离线复核已发布结果

复算和交互页只用 Python 标准库。两个命令都读取脱敏的 `report.json`。交互页写到新目录，直接在浏览器打开即可使用。

```powershell
$d = "09_agent/branchwise09"
$out = "artifacts/branchwise-inspection"
New-Item -ItemType Directory -Path $out -ErrorAction Stop
python -B -X utf8 "$d/recount_branch.py" "$d/report.json"
python -B -X utf8 "$d/view_branch.py" "$d/report.json" "$out/comparison.html"
```

按[预登记口径](protocol.md)复核 240 份主测和 48 份残留复检。A 复跑 8296cc5 的最终方案，B 保留 A 的候选，增加未改支路否决，C 可以重新求解、逐器件验收及处理异议。重点看 A 到 B、B 到 C 各自拦住和失去的案例。C 的同候选、新增预览、更换预览可分别筛选。等价预览未写出时不计端到端成功。逐案复算能核对分母、配对差异及费用。要验证具体双文件和原始请求，需保留本地封存件。

在已安装项目和测试依赖的 Python 3.12 环境执行以下单测。Node.js 用于页面逻辑测试，缺失时可查看跳过原因。完整复跑还要先配置 [ngspice](../inverse09/spice.md)，放在 PATH 中或设置 `INVERSE_NGSPICE`。

```powershell
python -B -X utf8 -m pytest -p no:cacheprovider -q -rs $d
```

## 2. 取固定修订并冻结

使用全新的工作目录。第一条下载命令访问公开仓库，核对许可和摘要。已有[固定来源副本](sources.md)时，可跳过下载并将 `$src` 指向副本目录。后续检查、注入、锁定均离线完成。

```powershell
$d = "09_agent/branchwise09"
$w = "artifacts/branchwise-reproduction"
$r = "$w/run"
$src = "$w/sources"
New-Item -ItemType Directory -Path $w -ErrorAction Stop
python -B -X utf8 "$d/fresh_branch.py" $src --fetch
python -B -X utf8 "$d/fresh_branch.py" $src
python -B -X utf8 "$d/branch_inputs.py" $src $r
python -B -X utf8 "$d/branch_flow.py" lock $r
```

确认输出含 `sealed 12 288`。种子 27091289，每板 24 份。输入清单和上游代码摘要写入 `freeze.json`，新增算法与[审批规则](policy.md)锁入 `rules.json`。保持代码和文件不变。冻结后将 `truth` 和原件留给评分程序，盲审阶段只用受损副本与已登记请求。对这批已公开工程重新运行属于同组复跑。

## 3. 分阶段运行

仅 `first`、`ask`、`post`、`review` 带正数上限时调用模型。使用本机进程环境中的 `LCE_GPT_API_KEY`，不要把密钥写进命令、脚本或日志。上限单位是请求数，不限制美元金额。

| 阶段 | 示例上限 | 如何计数 |
| --- | ---: | --- |
| first | 288 | 本次新增的初审数，不能超过 pending。无上限参数只核查并显示计划 |
| ask | 2016 | 288 × 7，包含已有回执和共享引用。每案最多有 probe、options、masked 和四批全板遮值 |
| post | 576 | 288 × 2，按 audit、post 的逻辑请求总数计算，也含已完成和共享部分 |
| review | 288 | 必须覆盖全部剩余独立盲审。先不带上限运行，将每批 pending 相加。合计为零可跳过付费命令 |

首次从空目录运行，先核实初审待发数为 288，再执行下一条。初审完成后，plan 生成复核投影，rebuild 生成修复及修后请求。ask 和 post 必须指定正数上限，实际逻辑数超过所给上限时会中止，之前的调用可能已经计费。

```powershell
python -B -X utf8 "$d/branch_flow.py" first $r
python -B -X utf8 "$d/branch_flow.py" first $r --cap 288
python -B -X utf8 "$d/branch_flow.py" plan $r
python -B -X utf8 "$d/branch_flow.py" ask $r --cap 2016
python -B -X utf8 "$d/branch_flow.py" rebuild $r
python -B -X utf8 "$d/branch_flow.py" post $r --cap 576
python -B -X utf8 "$d/branch_flow.py" seal $r
python -B -X utf8 "$d/branch_flow.py" prepare $r
python -B -X utf8 "$d/branch_flow.py" review $r
```

seal 封存上游决定。prepare 生成三组候选及独立盲审请求，保存 `prepared.json`。review 每批最多 288 份，上限可到 864。若待发总数超过 288，先重新核对预算，批准后把下方 288 改为实际剩余总数。程序会在发送前拒绝不足的 review 上限。

```powershell
python -B -X utf8 "$d/branch_flow.py" review $r --cap 288
python -B -X utf8 "$d/branch_flow.py" finish $r
python -B -X utf8 "$d/branch_flow.py" grade $r
```

finish 核查回执、将获准副本写入本地 `loop-verdicts`，并产生 `locked.json`。只有封存成功后才运行 grade，对照原件评定完整电气等价性，保存 `branch-report.json`。这些操作不会写回用户工程。

## 4. 共享计费与中断处理

- 三组共享上游回执。ask 和 post 在各自的同名子阶段内复用字节相同的请求。首次付费案保留原始回执，其他案以 `.shared` 指向它，并有一致的 `.started` 摘要和 `.json` 副本。初审和 review 按独立票据核算。逐案账单将共享费用归给首次付费案。用复算输出的 `allPaidCalls`、`sharedReferences` 和 `logicalCalls` 对账，避免按回执文件数重复计费。
- 中断后先停止同阶段其他进程，保留现场。存在完整且可核验的回执时，在同一运行目录恢复当前发送阶段。first 先查 pending，再按剩余数发送。ask 和 post 沿用完整逻辑上限。review 再查各批 pending。已完成的离线阶段无需重跑，尤其不要重复创建冻结目录或覆盖已有封存。
- 有 `.started` 却没有相应 `.json` 时，先查请求摘要、连接中断位置和服务方用量。程序仅对明确发生在发送前的指定 TLS 握手失败自动重试。状态不明时保留标记，先核实有无扣费及可恢复回执。共享引用残缺时还需核对原付费案，避免重新发送。不要删除标记强行续跑或补造回执。
- 人工确认可恢复的中断应单独存档。发布程序读取 `$w/interruptions/<独立记录目录>/interruption.json` 中的 `stage`、`key`、`hash`，分别对应回执目录前缀、票据文件名去掉扩展名、原始请求摘要。它会核对恢复后的同名回执和摘要，汇总为 `interrupted`。未取得成功回执的尝试无法从本地用量推算扣费，另按服务方账单核对。

## 5. 导出与发布验收

以下命令仅在本机生成文件。两个 JSON 输出都需要新文件名。先让发布脚本校验封存摘要及脱敏前后的复算结果，再独立复算并打开交互页抽查。

```powershell
python -B -X utf8 "$d/publish_branch.py" $r "$w/report.json"
python -B -X utf8 "$d/publish_sites.py" $r "$w/sites.json"
python -B -X utf8 "$d/recount_branch.py" "$w/report.json"
python -B -X utf8 "$d/view_branch.py" "$w/report.json" "$w/comparison.html"
python -B -X utf8 -m pytest -p no:cacheprovider -q -rs $d
```

核对 `verified` 的封存摘要与 finish 一致、费用与逐案合计一致。检查 12 板的 288 份记录、每组误拒和误修分母、三故障和独立无模板位置。另导出的位点诊断只分析评分后的 120 份缺件相关副本，分开看网络、几何、标称和整案成功。发布前逐项检查脱敏文件。原件、运行目录、请求、回执、中断档案和本地配置均留在本机。
