# 离线复核与受控复跑

在开发分支根目录运行，使用 Python 3.12 和项目依赖。先看[结果和边界](README.md)、[来源](sources.md)、[抽样](protocol.md)和[原生验证](native/README.md)。交互 HTML 仅用公开逐案统计，输出文件需未创建。

## 复算已发布的数据

```powershell
$d = "09_agent/rescan09"
python -B -X utf8 "$d/scan_score.py" "$d/report.json"
python -B -X utf8 "$d/independent.py" "$d/report.json" --out independent.json
python -B -X utf8 "$d/view_scan.py" "$d/report.json" review.html
python -B -X utf8 -m pytest -p no:cacheprovider -q "$d"
```

无须凭证。独立计算器只依赖标准库，按逐案记录核对成本、分母、分组和配对变化。页面可切换全部、9 板、8 板，筛选三故障、无参照、残留告警和误修。测试默认跳过本机旧工程归档。若已有上轮完整实验目录，设 RUN_REMNANT_OLD=1 复跑旧版扫描回归。

## 从上游工程开始

```powershell
$work = "artifacts/rescan-replica"
$r = "$work/run1"
python -B -X utf8 "$d/fresh_rescan.py" "$work/sources" --fetch
python -B -X utf8 "$d/scan_inputs.py" "$work/sources" $r
python -B -X utf8 "$d/scan_calls.py" $r
```

只使用全新目录。原件与声明按固定版本下载，核验摘要后才生成副本。末行只盘点请求。仓库不包含设计原件、完整响应、密钥或模拟器。运行本机工况计算需要 ngspice，默认从 PATH 或 INVERSE_NGSPICE 读取，本轮为 44.2。参考[既有运行说明](../inverse09/spice.md)。

## 重新计费运行

按顺序执行，任一步失败先暂停查看。只有 --send、ask 和 post 使用当前进程的 LCE_GPT_API_KEY。不要将个人原件放入本实验目录。上限按最坏调用数设定，费用由模型用量决定。重新运行的推断和用量可能不同。

```powershell
python -B -X utf8 "$d/scan_calls.py" $r --send 288
python -B -X utf8 "$d/scan_driver.py" plan $r
python -B -X utf8 "$d/scan_driver.py" ask $r --cap 864
python -B -X utf8 "$d/scan_driver.py" rebuild $r
python -B -X utf8 "$d/scan_driver.py" post $r --cap 576
python -B -X utf8 "$d/scan_driver.py" seal $r
python -B -X utf8 "$d/scan_driver.py" grade $r
python -B -X utf8 "$d/publish_scan.py" $r --export "$work/report.json"
```

本轮采用分阶段流水执行。待首轮回执逐案写完后才生成相应的二阶段请求。二审逐案等待两版结果。同案已有回执须通过请求和模型配置核对。存在发送标记但无回执时要先核对是否实际发送、是否产生费用，禁止自动重发。只有封存后的评分程序才通过独立真值区核对原件及未选对象。

## 仅限完成评分之后

```powershell
python -B -X utf8 "$d/scan_effect.py" $r "$work/report.json" "$work/scan_effect.json"
python -B -X utf8 "$d/pin_probe.py" $r "$work/report.json" "$work/hidden" "$work/pin_probe.json"
```

第一步复扫两版最终落盘结果。第二步仅使用既有两组遮值响应，遮蔽未用器件定义，单独生成试修预览并在另一阶段比对原件。上轮回放改用其已完成的实验目录和逐案文件，另选新输出目录。补充实验均不回填主测。原生编辑器独立复跑命令在[原生说明](native/README.md)。
