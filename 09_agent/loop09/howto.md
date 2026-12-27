# 离线复核、工程诊断和复跑

从仓库根目录运行，使用项目的 Python 3.12 环境。统计和交互页只用标准库。处理工程需安装项目依赖，仿真配置见 [ngspice](../inverse09/spice.md)。文中输出文件及新运行目录应事先不存在。

## 核对本轮成绩

```powershell
$d = "09_agent/loop09"
python -B -X utf8 "$d/recount.py" "$d/report.json"
python -B -X utf8 "$d/view_loop.py" "$d/report.json" comparison.html
python -B -X utf8 -m pytest -p no:cacheprovider -q $d
```

[复算程序](recount.py)逐项核对主测和残留分组、每块板、每种故障的 A/B/C 结果，并依据每条回执中的五类计数重算费用。公开摘要不含模型对话和原始设计。二次读取修复文件与原件做等价比较需要本机留存的封存目录。交互页不需要联网，可以选择三故障、最严无模板、误拦、误修等条件，按位号检索并展开原始诊断和每步剩余问题。

## 检查自己的 EAGLE 工程副本

目录中使用 board.sch 和 board.brd。后一条命令声明候选改动的精确范围，检查网络、标称、对象范围和三项拦截条件。检查程序拒绝将同值未修改的器件计作有效编辑。

```powershell
python -B -X utf8 "$d/check_copy.py" damaged
python -B -X utf8 "$d/check_copy.py" damaged --candidate edited --edit open:R1.1 --edit value:C5
python -B -X utf8 "$d/check_copy.py" damaged --preview review-output
```

open 为补接点，value 为改 PCB 单侧值，common 为两侧同步改值，lost 为重建。默认只读。最后一条仅在找到唯一物理落点和可验算的候选时另存双文件，保留依据、假设和预览警报。输入、建议、推定工况和自动放行的区别见[厂家证据](devices.md)。离线入口不调用模型，不批准生产写回。嘉立创原生工程另见 [CLI 核验](native/README.md)。

## 从固定版本重跑整套试验

[抽样清单](sources.md)及[协议](protocol.md)锁定公开工程和 A/B/C 分组。这里按顺序给出命令。实测时部分阶段按已落盘回执并行。换一个新目录后，先下载来源并核实固定摘要。下列初始三步不调用付费服务。

```powershell
$w = "artifacts/loop-replica"
$r = "$w/run1"
python -B -X utf8 "$d/fresh_loop.py" "$w/sources" --fetch
python -B -X utf8 "$d/loop_inputs.py" "$w/sources" $r
python -B -X utf8 "$d/loop_flow.py" lock $r
```

下段的 first、ask、post、review 需要为当前进程配置 LCE_GPT_API_KEY。启用 --cap 会付费。first 指定本次新增请求数量，ask 和 post 为含复用回执的阶段调用上限，review 最多为每案一次。其余阶段离线。每步成功后再运行下一步。

```powershell
python -B -X utf8 "$d/loop_flow.py" first $r --cap 288
python -B -X utf8 "$d/loop_flow.py" plan $r
python -B -X utf8 "$d/loop_flow.py" ask $r --cap 2016
python -B -X utf8 "$d/loop_flow.py" rebuild $r
python -B -X utf8 "$d/loop_flow.py" post $r --cap 576
python -B -X utf8 "$d/loop_flow.py" seal $r
python -B -X utf8 "$d/loop_flow.py" prepare $r
python -B -X utf8 "$d/loop_flow.py" review $r --cap 288
python -B -X utf8 "$d/loop_flow.py" finish $r
python -B -X utf8 "$d/loop_flow.py" grade $r
python -B -X utf8 "$d/recount.py" "$r/loop-report.json"
```

成功回执按请求摘要、模型和推理配置校验。发送后没有响应时保留原始标记，核对请求、错误和计费，再决定是否重发。多次出现的进度小计不能累加。首轮与复跑的模型输出可能不同。重新执行 A 的基线使用 [limits09](../limits09/) 程序，新的来源、种子和锁定内容在 loop_inputs.py 中，旧基线配置内的旧来源仅用作代码完整性校验。

## 事后诊断

检查工具中的 developmentAdvisories 为事后开发的提示，不改变三版判决。下列第一条只在整套试验完成评分后使用。第二条复用本机早期三轮的原始放行与受损文件，只检验补充提示的作用。

```powershell
python -B -X utf8 "$d/review_risk.py" $r "$w/development.json"
python -B -X utf8 "$d/legacy_review.py" artifacts "$w/earlier.json"
```
