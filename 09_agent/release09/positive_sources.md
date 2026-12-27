# 单侧订货号专项来源

专项只检查公开工程原件的供货字段可用性。按器件和型号关键词富集，不能用来估计自然出现频率。主组和专项组独立编号、独立报告，专项不计入主组的项目数。

## 核准的独立设计

z01 为 [Mini Differential IR Endstop](https://github.com/liutas4x4/IR-probe_byDC42/tree/0d9f8cabae6abe0d3a5aa5bd90ad5ffa57748195)。根目录 [LICENSE](https://github.com/liutas4x4/IR-probe_byDC42/blob/0d9f8cabae6abe0d3a5aa5bd90ad5ffa57748195/LICENSE) 为 GPL-3.0，文件内部封装库另含署名及相同方式共享说明，保留全部原始声明。仅发布清单和核验脚本。上游 README 说明该设计基于 David Crocker 的红外探头，重新绘制了 PCB。仓库所有者与历史不同，原设计作者相关的另一仓库 dc42/OrmerodSensorBoard 曾在 intentpair09 列出，当时状态为 unavailable，文件清单为空。按潜在作者相关的附加样本单列。

板上 19 个元件，6 个可注入 R/C 位置，其中 5 个位置通过原有 view_order.inspect 原件检查。5 个位置的独立订货号解析与双端已装标称一致，均未识别出显式厂家字段。此类证据与同时存在厂家名称和厂家料号的条件分开统计。没有补写字段、运行模型、注入故障或按修复结果筛选。

## 筛选与排除

通过 GitHub 公开代码检索 SMD-RES、I0805-M2012、RC0603FR-0710KL、0805W8F、TAJA 等关键词与 EAGLE XML 标记。按仓库固定到检索到的提交，最多尝试三个同名原理图与 PCB 对，每文件最多 4 MB。沿用 release09 累计历史排重，并逐项比对 151 个已选历史设计的器件布局和连线签名。未收取过的设计不具备可比较的物理签名。按仓库、作者账号、已有修订、文件摘要和名称别名另行排重。

累计尝试 105 个新仓库，55 个文件对完成结构检查。有 11 个仓库检出合计 72 个可注入位置，包含不同仓库中同板的重复命中。10 个仓库因许可范围无法确认或用途受限而排除，保留 1 个。按仓库最后一次尝试，另有 56 个受网络或大小限制、3 个文件不可得、6 个格式不符、4 个名称重合、25 个没有解码位置。尝试过的仓库均纳入排除表，累计覆盖 5467 个仓库、10272 份不同设计文件摘要。网络未取到的候选不能当作阴性。

## 复核

从开发仓库根目录运行，使用项目已有 Python 依赖。

```powershell
$d = "09_agent/release09"
python -B -X utf8 "$d/test_positive_sources.py"
python -B -X utf8 "$d/publish_positive_sources.py" artifacts/release09/positive/sources
python -B -X utf8 "$d/publish_positive_sources.py" artifacts/release09/positive/replay --fetch
```

最后一行按固定提交联网复取，校验根目录许可与 README 以及两份 XML 的 SHA-256。前两行离线。后续抽样用 publish_positive_sources.exclusions() 读取完整排除集，并在 layouts() 基础上追加 projects() 的设计签名。

