# 本机复核及重新运行

在开发分支根目录、Python 3.12 和仓库测试依赖环境运行。入口使用相对路径。先阅读[抽样及计分协议](protocol.md)、[第二阶段冻结口径](policy.md)、[仿真限制](conditions.md)与[原生回放](native/README.md)。

## 只读复核

```powershell
$d = "09_agent/operating09"
python -B -X utf8 "$d/opscore.py" "$d/report.json"
python -B -X utf8 "$d/view_operating.py" "$d/report.json" review.html
python -B -X utf8 -m pytest -p no:cacheprovider -q "$d"
```

这些步骤不需要密钥。逐份发布的内容包括故障类别、预测及检测位点、独立评分结果、反事实候选及验算摘要、分阶段用量。opscore 核对阶段覆盖、计数和总账。测试会再用 scorecard 独立核对分组、误修和完整恢复。交互页需使用不存在的输出路径。原始 XML、模型回执和 ngspice 缓存留在本机，复算逐字节等价需这些证据。私有目录上的 export_trial.py 会额外核对独立审查请求摘要、未决调用、遮值字段与封存副本。

## 从公开原件重新生成

```powershell
$new = "artifacts/operating-replica"
$r = "$new/trial"
python -B -X utf8 "$d/fresh_operating.py" "$new/sources" --fetch
python -B -X utf8 "$d/cohort.py" "$new/sources" $r
python -B -X utf8 "$d/calls.py" $r
```

第一次下载固定的[上游文件和许可声明](sources.json)，按 SHA-256 验证后写入新目录。第二步按固定种子生成 288 份副本，写出独立真值区和首轮请求摘要。第三步只盘点调用数。初审数据只含公开项目的电路投影。本程序为受控实验入口，不接收用户的生产设计。

## 显式启动计费和本机仿真

以下步骤限新目录，每条成功后继续。calls --send、ask --cap、post --cap 会使用当前进程的 LCE_GPT_API_KEY，按返回用量计费。其他步骤可以在无凭证的单独进程中运行。需要可调用的 ngspice，默认读取 PATH 或 INVERSE_NGSPICE，详见[支路仿真](conditions.md)。本次版本 44.2，详见[运行环境](../inverse09/spice.md)。建议与上述模型调用分开启动本机工作进程。

```powershell
python -B -X utf8 "$d/calls.py" $r --send 288
python -B -X utf8 "$d/paired.py" plan $r
python -B -X utf8 "$d/paired.py" ask $r --cap 864
python -B -X utf8 "$d/paired.py" rebuild $r
python -B -X utf8 "$d/paired.py" post $r --cap 576
python -B -X utf8 "$d/paired.py" seal $r
python -B -X utf8 "$d/score_trial.py" $r
python -B -X utf8 "$d/export_trial.py" $r --export "$new/report.json"
```

- 首轮按明确的新增次数启动。ask 对每份副本独立复检，按需分别做遮值推断与竞争假设推断。post 复核前后两版的写入候选。上限按每份所有阶段都触发设置。相同案例的相同二审请求共用回执，跨案例不共享。复现受模型随机性影响。
- 本轮按依赖流水执行。plan 在首轮回执陆续写完时处理完成项，ask 只读取已写好清单的请求，rebuild 在首轮索引封存后等待需要的两种推断回执，post 等待逐份候选。网络命令有独占启动标记，只有已完成且摘要吻合的回执可重用。出现孤立启动标记时需先与服务端账单核对，不自动重发。
- seal 依据独立复核只复制获准文件，验收失败的暂存文件不进入最终结果。grade 在所有文件索引匹配后解封真值，并独立计算原件与写出结果的电气等价。复算输出使用全新路径。所有模型推断、支路仿真和原生编辑器试验都在隔离副本开展。

评分时应从 score_trial.py 启动。首次封存后直接执行 paired.py grade，旧目录的同名模块抢占了导入路径，进入评分前中止。先加载本轮驱动后再调用原评分函数，未改动冻结代码、判定、回执或评分标准。

## 评分完成后单独盘点原件

```powershell
python -B -X utf8 "$d/exposure.py" $r "$new/exposure.json" "$new/load-cache"
python -B -X utf8 "$d/rail_review.py" $r "$new/rail_post.json" "$new/rail-post"
```

这两条命令在封存评分后运行，均需新输出路径和新缓存目录。第一条从各正常工程取可识别的等值支路，以 0.5、1、2 倍标称值比较响应。输出按位号去重后的工况可用范围、阈值及测量值。清单中的 passives 是分析器提取的 R/C，targets 是故障注入程序可用的子集。第二条额外分析 MIC5225 输出并标注跨稳压器取值的在板电容修改。只读评分输入，保持已封存的盲测结果不变。详细电路假设见[工况文档](conditions.md)及[误报分析](README.md)。
