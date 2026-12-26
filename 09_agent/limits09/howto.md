# 复核、反算与重新运行

使用 Python 3.12，在仓库根目录安装项目依赖。运行仿真另需 ngspice，见[仿真设置](../inverse09/spice.md)。命令用 PowerShell 示例，每步成功后再运行下一步。所有输出路径均应选用新文件。

## 离线复算

```powershell
$d = "09_agent/limits09"
python -B -X utf8 "$d/limit_score.py" "$d/report.json"
python -B -X utf8 "$d/verify_limits.py" "$d/report.json" --out independent.json
python -B -X utf8 "$d/view_limits.py" "$d/report.json" limits.html
python -B -X utf8 -m pytest -p no:cacheprovider -q "$d"
```

独立计算器只用公开的逐案统计和标准库。它核对费用、定位、原始候选、仲裁修正和新验收的分母，无法仅靠统计重新读取私有工程。A/B/C 三组在 controls 中，B 对应 corrected。arbitration.raw 是给 C 的候选套用基础二审判据，不能拿它代替 B。交互页支持筛选工程、无模板位置、三故障、数值约束、门禁变化等，展开每份副本可查看目标位号、判据和分支证据。

## 自己的 EAGLE 工程副本

将要复核的 XML 原理图、PCB 副本命名为 board.sch 和 board.brd 放在同一目录。下列入口不联网、不调用模型或仿真、不写入工程。它复用本轮的反向方程，并可额外加载已知工况。盲测未提供下例中的外部设计目标。

```powershell
python -B -X utf8 "$d/solve_design.py" ./example --output local-check.json
python -B -X utf8 "$d/solve_design.py" ./example --requirements requirements.json --output constrained.json
python -B -X utf8 "$d/solve_design.py" ./example --candidate ./edited --edit value:R3 --edit open:C2.1 --output comparison.json
```

已知要求文件以位号为键，每个目标只填一种独立要求。以下数值为演示输入，请只为拓扑匹配的真实支路提供实际设计目标。

```json
{
  "R1": {"tapRangeV": [1.60, 1.70]},
  "C3": {"bandHz": [900, 1100]},
  "C7": {"requiredHoldS": 0.001}
}
```

- 分压按高阻测量点和明确供电求阻值，RC 按单极点响应求频带，保持时间按恒流或并联电阻模型计算电压下降 5% 所需的总容量。电阻输出单位为 Ω，电容为 pF。多解或缺工况时不拿典型值当精确值。
- 只接受从工程识别出的相符支路，拒绝缺失、歧义和未知位号。单位、元件公差、介质降额和真实负载需要另行确认。输出需人工核对。
- 比较候选时逐一列出允许的编辑。value 指单侧改值，common 指同步改值，open 指修复接点，lost 指恢复缺件。清单以外的 XML 变化、断网与两侧标注冲突会进入提示。完整自动求解与修复流程还需要独立盲审和仿真。
- additionalChecks 单列解封后开发的悬空端点、左右通道失配及新增串联电阻与邻件同值检查。即使三项都为空，也只作为复核参考。

## 解封后开发回放

用前文离线复算的目录变量 $d，令 $work 指向已生成 sources 和 run1 的本地目录。仅在判分结束后运行。以下输出保留在本机，无需模型服务。预览文件按新路径写入，参数和几何结论各自保留。分压示例需 ngspice。三项统计依次对应 [development.json](development.json) 的 audit、slot、divider。

```powershell
$r = "$work/run1"
python -B -X utf8 "$d/after_check.py" $r "$work/report.json" "$work/post.json"
python -B -X utf8 "$d/recover_slot.py" propose "$r/inbox" "$work/slot-check"
python -B -X utf8 "$d/recover_slot.py" grade $r "$work/slot-check"
python -B -X utf8 "$d/logic_sweep.py" "$work/sources" "$work/spice-cache" "$work/logic.json"
```

## 从公开来源复跑

[来源](sources.md)和[冻结协议](protocol.md)列出排除规则、许可、流程及分母。此处只下载固定版本和准备请求。新副本目录不得包含私人设计。

```powershell
$work = "artifacts/limits-replica"
$r = "$work/run1"
python -B -X utf8 "$d/fresh_limits.py" "$work/sources" --fetch
python -B -X utf8 "$d/limit_inputs.py" "$work/sources" $r
python -B -X utf8 "$d/limit_calls.py" $r
```

下段的 --send、ask、post 使用当前进程中的 LCE_GPT_API_KEY，会产生费用。上限是调用次数，金额依令牌而定。需要掌握实际预算再启动。已有成功回执按请求和配置核对后复用。TLS 握手失败且尚未发送正文时可保留失败记录后重试。其他有发送标记却没有回执的请求先查明中断位置和用量，不能直接重发。推断有随机性。

```powershell
python -B -X utf8 "$d/limit_calls.py" $r --send 288
python -B -X utf8 "$d/limit_driver.py" plan $r
python -B -X utf8 "$d/limit_driver.py" ask $r --cap 2016
python -B -X utf8 "$d/limit_driver.py" rebuild $r
python -B -X utf8 "$d/limit_driver.py" post $r --cap 576
python -B -X utf8 "$d/limit_driver.py" seal $r
python -B -X utf8 "$d/limit_driver.py" grade $r
python -B -X utf8 "$d/publish_limits.py" $r --export "$work/report.json"
python -B -X utf8 "$d/verify_limits.py" "$work/report.json" --out "$work/independent.json"
python -B -X utf8 "$d/check_masks.py" $r "$work/report.json" "$work/mask_stats.json"
python -B -X utf8 "$d/check_channels.py" $r "$work/report.json" "$work/channel_stats.json"
```

实际运行按回执逐案流水执行，所有决策封存后才启用原件评分。检查通道脚本把可疑名称列到本机控制台，仅公开数量。原生验证在独立的嘉立创工作进程和隔离工程目录中完成，见[原生记录](native/README.md)。
