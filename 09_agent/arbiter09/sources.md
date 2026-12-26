# 新留出工程来源与结构抽样

[公开来源清单](sources.json)保存仓库、固定提交、硬件许可、工程文件链接、SHA-256、结构统计与候选顺序。12 个项目各取一对原理图和 PCB，Adafruit 8 个、SparkFun 4 个。硬件许可为 CC BY-SA 3.0 的有 11 个，CC BY-SA 4.0 的有 1 个。全部重新核对了固定提交下的 24 份 XML 和 24 个许可文件引用。SparkFun 的 README 兼作许可声明，两个引用可共用同一文件。

## 来源和排除

- 沿用 [rescan09](../rescan09/sources.json) 及更早历史，连同只做过结构筛查但未入选的项目，一并排除 1,198 个仓库、704 个修订、1,400 个设计摘要。旧的只读目录中未读取过工程的 139 个候选，加上 GitHub 公开搜索补充的 144 个仓库，共 283 个新候选。搜索取 Adafruit 名称含 PCB 及 SparkFun 名称含 Qwiic 或 Breakout 的非归档公开非分叉仓库，补充池限制报告容量大于 4、低于 13,500 KiB。此前已审查仓库不回填。具体抽样以冻结名录为准，实时搜索顺序会变化。
- 在每个归档中取文件名按字典序最小的同主名 .sch、.brd 对，要求硬件许可可确认、能解析 EAGLE XML、共同接入 8 至 50 个位号、至少 5 个电阻电容、1 个 U 或 IC、3 个信号网络和 4 个可注入的两端元件。42 个通过初筛。筛选过程只使用来源、许可和结构信息。
- 逐个核对仓库、提交、任一设计文件摘要、归一化名称、型号和系列。锁定前补查含两位数字的型号前缀、名称前三个非通用词和 RFM LoRa 模块近亲，剔除相应历史或组内近似项目。不同板仍可能共享器件、平台和参考电路，排除规则无法识别所有未在名称中体现的相似设计。

## 无模板分层

在已有 [roles09](../roles09/role_inputs.py) 的位号、器件类型、封装和网络分组上，增加器件库、器件、封装、工艺和属性中的 SI 定值线索。示例包括 .1UF-CER、10K-1%、1K-1%。不读取原始实例的 value 字段作定值线索。此项属于库文本规则，不能解析任意厂商料号。

|分组|可注入位置数|判据|
|---|---:|---|
|noPeer|24|无可识别库定值，同种器件完整网络唯一，且器件库类型与网络大类组合唯一|
|noClass|21|无可识别库定值，同种完整网络唯一，且同种同网络大类无其他已接入器件|
|strictPeer|5|满足 noPeer，且同种同封装没有其他已接入器件|
|templateFree|3|兼具 strictPeer 和 noClass，分布于三个不同工程|

每组可注入位置数按原件位号统计，与实际副本例数分列。内嵌符号和封装定义仍可用。每板优先按 templateFree、strictPeer、noClass、noPeer 位置数降序排列，各项上限 4。同优先级按固定盐与仓库名的 SHA-256 排列。旧口径统计保留为 legacy 前缀字段。此批 12 板的可注入位置未发现隐性定值引起的分层变化，不能据此估算排除规则在其他设计的增益。

## 复算

从开发分支根目录运行，均不调用计费模型。最后一条从固定上游版本重建工程，建议使用新目录。

```powershell
python -B -X utf8 -m pytest -q 09_agent/arbiter09/test_fresh_arbiter.py
python -B -X utf8 09_agent/arbiter09/fresh_arbiter.py artifacts/arbiter09/sources
python -B -X utf8 09_agent/arbiter09/fresh_arbiter.py artifacts/arbiter-replay/sources --fetch
```
