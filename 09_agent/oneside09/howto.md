# 使用、复核与重跑

## 自有双图副本

从开发分支根目录运行，使用 Python 3.12 和项目依赖。每个输入目录包含 EAGLE XML 的 `board.sch` 与 `board.brd`。以下操作只读输入，完全离线。

```powershell
$d = "09_agent/oneside09"
python -B -X utf8 "$d/view_local.py" damaged
python -B -X utf8 "$d/view_local.py" damaged --candidate changed --edit open:R1.1 --edit value:C3
python -B -X utf8 "$d/view_local.py" damaged --preview new-folder
```

- 第一条对未修改的 R/C 逐件遮值，核对厂家信息与角色并报告存疑项。没有在线估值时，`validMask` 为假，依赖模型区间的异常筛查不可用。未能确定标称与已验证匹配分列。
- 第二条声明候选相对原件的全部变更。接点用 `open`，PCB 单端改值用 `value`，双侧同步改值用 `common`，两侧新增器件用 `lost`。核查 `individual`、`identities`、`unmodified` 和 `remaining`。
- 第三条使用不存在的输出目录。检查 `previewWritten` 与 `steps`。若有可复核的修改，`proposed` 保存候选双图，`local` 保存可单独逆验的子集，可能只包含部分修改。非唯一参数和覆铜轮廓推测只可用于预览。离线工具由人工决定是否采用，不生成整板放行许可。
- 离线 CLI 可用于检查已有改动及尝试新增标称、缺件候选。完整的断路、单侧改值、仿真和 GPT 审核流水线属于下方评测程序。

## 单侧料号预览

解封后新增的 `view_order.py` 可单独使用，不参与冻结成绩。第一个命令只读取双图。若有 `discrepancy=true` 的条目，可在第二个命令中指定对应位号。多个位置用多个 `--ref`。预览目录必须全新。输出为 `proposed-order/manual` 下的双图副本，仅供人工复核。

```powershell
$d = "09_agent/oneside09"
python -B -X utf8 "$d/view_order.py" damaged
python -B -X utf8 "$d/view_order.py" damaged --ref R1 --preview proposed-order
```

只处理可读、两端当前标称相同且连接完整的器件。输出字段 `manufacturerPresent` 表示厂家字段可用，`q` 以 Ω 或 pF 计。无厂家字段的候选需核实实际订货信息。标称相符也须确认额定值和极性。没有完整候选时不应跳过这些复核。

## 使用公开账本复算

下列命令仅用标准库及库内文件，均不产生模型费用。交互页可筛选工程、故障类型、单侧证据、局部保留、阻断与整案写出。

```powershell
$d = "09_agent/oneside09"
python -B -X utf8 "$d/recount_single.py" "$d/report.json"
python -B -X utf8 "$d/recount_delta.py" "$d/report.json"
python -B -X utf8 "$d/view_single.py" "$d/report.json" comparison.html
python -B -X utf8 -m pytest -p no:cacheprovider -q $d
```

复算程序验证 288 条记录、案型分布、初审与复检分母、逐项验收状态和共享费用。逐工程移除结果给出 C 相对 A 的变化范围。重验电气语义、原始回执和文件摘要需要保存的本地封存件。

## 从固定来源重新执行

重跑公开工程只用于复现。下一轮独立验证须排除这些来源。运行环境需安装项目的 EAGLE 几何和分析依赖，并按 [ngspice 使用说明](../inverse09/spice.md) 配置仿真。选择一个全新的运行目录，命令逐条执行，出现错误先停止并检查。

```powershell
$d = "09_agent/oneside09"
$w = "artifacts/single-reproduction"
$r = "$w/run1"
python -B -X utf8 "$d/fresh_single.py" "$w/sources" --fetch
python -B -X utf8 "$d/single_inputs.py" "$w/sources" $r
python -B -X utf8 "$d/single_flow.py" mask $r
```

核对输出中 sealed 对应 12 个工程 288 份副本。mask 和 review 不加上限只统计请求。**只有下方指定正数上限的命令才会使用进程环境中的 LCE_GPT_API_KEY 并产生费用。** 上限按待发的唯一请求数计算，须覆盖该阶段尚未完成的全部请求。116 是本次遮值请求数，修后审核上限由上一步 pending 决定。下例通过交互输入待发数，已有回执的请求不会再次发送。

```powershell
python -B -X utf8 "$d/single_flow.py" mask $r --cap 116
python -B -X utf8 "$d/single_flow.py" lock $r
python -B -X utf8 "$d/single_flow.py" prepare $r
python -B -X utf8 "$d/single_flow.py" review $r
$pending = Read-Host "核对并输入 review 的 pending 数"
python -B -X utf8 "$d/single_flow.py" review $r --cap $pending
python -B -X utf8 "$d/single_flow.py" finish $r
python -B -X utf8 "$d/single_flow.py" grade $r
```

锁定后不得更改求解、验收、计分规则或封存输入。完整回执需要 `.started` 摘要与 `.json` 对应。握手发送前中断可以在核对异常栈后重试。缺少有效回执时须先排查服务端计费或可恢复响应，不要直接删除标记。若核实后重新发送，把原标记与记录另存到 `$w/interruptions/独立编号/`，记录名为 `interruption.json`，包含 stage、key、hash、reason，即请求阶段、回执文件主名、请求摘要和中断原因。核对恢复请求摘要后再计费。所有统计以有效回执为准。

以下发布命令只读封存输入。JSON 输出必须使用新文件名。最后两条分别复核局部副本和主测外的料号专项，均不调用模型。补测使用同批工程，仅观察定值和修改效果。

```powershell
python -B -X utf8 "$d/publish_single.py" $r "$w/report.json"
python -B -X utf8 "$d/publish_sites.py" $r "$w/gaps.json"
python -B -X utf8 "$d/publish_local.py" $r "$w/local.json"
python -B -X utf8 "$d/publish_challenge.py" $r "$w/challenge.json"
```

公开账本不含原始双图、走线坐标、工程目录、请求正文、原始模型回复或密钥。按入选工程的仓库声明分别核实使用和再分发范围。

如需复算开发回放，先完成主组封存和计分。以下命令要求本地封存摘要与公开专项账本完全一致，调用离线提议器并独立读取双图验算。不使用该组结果改写放行记录。

```powershell
python -B -X utf8 "$d/publish_order.py" $r "$w/order.json"
```

## 严格无模板补测

另取与前 12 个工程排重的新来源。只测试严格无模板位置。每板 1 份正常样本，每个入选位置各做 1 份单缺件、1 份缺件加单侧错值和断路、1 份缺件加同步错值和断路。两个三故障变体选用相同的其他位号。该组有意富集困难位置，单独封存，不计入主试验汇总。使用相同的模型、求解和审批代码。

已下载的补测双图放在 `$u/sources`。参见[补测来源清单](extra_sources.md)。按阶段检查待发数。下面两条使用正数 cap 的命令会计费。

```powershell
$d = "09_agent/oneside09"
$u = "artifacts/single-reproduction/supplement"
$y = "$u/blind"
python -B -X utf8 "$d/publish_extra.py" freeze $y --sources "$u/sources"
python -B -X utf8 "$d/publish_extra.py" mask $y
$pending = Read-Host "核对并输入补测 mask 的 pending 数"
python -B -X utf8 "$d/publish_extra.py" mask $y --cap $pending
python -B -X utf8 "$d/publish_extra.py" prepare $y
python -B -X utf8 "$d/publish_extra.py" review $y
$pending = Read-Host "核对并输入补测 review 的 pending 数"
python -B -X utf8 "$d/publish_extra.py" review $y --cap $pending
python -B -X utf8 "$d/publish_extra.py" finish $y
python -B -X utf8 "$d/publish_extra.py" grade $y --output "$u/extra.json"
```
