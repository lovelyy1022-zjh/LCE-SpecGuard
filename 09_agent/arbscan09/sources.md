# arbscan09 主组工程来源

本组来自 12 个不同所有者的独立公开 EAGLE 项目。逐项复核 GitHub 公共仓库属性、非 fork 标记和固定版本。重新取得对应提交的 ZIP，核对归档版本和双图、说明、许可共 48 项文件摘要。[来源清单](sources.json)含提交、路径、SHA-256、筛查范围和结构签名。仓库级许可包括CC-BY-3.0 2 项、CC-BY-4.0 1 项、CC-BY-SA-3.0 1 项、CC-BY-SA-4.0 2 项、CC0-1.0 1 项、GPL-2.0 1 项、GPL-3.0 1 项、MIT 3 项，具体适用范围见各来源，未单独核验嵌入库的再分发权限。本仓库仅存索引和派生统计，原件与故障副本留在本机。

## 排除与筛查

- 以 [independent09 递归排除器](../independent09/publish_exclusions.py) 为准，覆盖此前主组、装配清单专项和嘉立创原生工程。共排除 5,787 个仓库、3,244 名所有者、4,465 个修订和 11,575 个历史文件摘要。另核对仓库名、工程主名、家族或系列及别名。
- 在 164 份历史板签名之上，按[既有供料来源的固定版本](../independent09/supply/sources.json)另行计算三块旧装配板的几何与连线签名。新板逐项对照 167 份旧签名，组内继续排重。相对布局及封装、忽略网络名与位号的焊盘连线，其中任一签名相同即跳过。整体旋转、重绘、重新布线等衍生关系仍可能遗漏。
- 按 GitHub 中 EAGLE XML、器件型号、厂家和供料字段检索，并补查旧列表中从未下载过的候选。实际尝试 337 个新仓库，149 个未取得有效归档，10 个缺少同主名的有效双图，150 个未满足结构、许可或排重要求。另有 1 个不纳入此次应用范围，0 个未通过复取或仓库元数据检查。其余 27 项进入排序。下次应合并本清单全部尝试记录与同轮其他专项来源。
- 每项含原理图和 PCB 文件，最多 76 个已连接位号，4 至 40 个 R/C 位号，至少 4 个符合注入要求。只检查原件结构与供应字段，核验每板 20 份主测、4 份独立复检共 288 份输入均不同。未用模型意见或修复成败选板。
- [固定排序](fresh_arbscan.py)优先严格无模板、可注入的订货号解码命中、有厂家料号的可注入位号、全部订货号解码命中、非重复位置、strictPeer、noClass、无模板通孔、通孔和有厂家料号的全部位号。每列最多计 4，降序排列。同仓库同分按文件主名升序，跨仓库同分按 `arbscan09-v1/` 与仓库全名拼接后的 SHA-256 升序，顺次排重并取 12 项。

## 原件覆盖

共有 173 个可注入 R/C 位点，含 18 个非重复位置、31 个通孔位置，严格无模板 4 个，来自 4 块板。3 块板有 37 个带厂家料号的可注入位号。原有解码器在 1 块原板上识别出 4 个可注入位置的订货号，计入结构覆盖。是否实际抽到此类位置、错值识别及恢复情况均需独立计分。

|编号|固定提交|许可|可注入|非重复|严格无模板|可注入且有料号|可注入且能解码|
|---|---|---|---:|---:|---:|---:|---:|
|p01|[emericp/domO](https://github.com/emericp/domO/tree/aa86ed4b1374c7315f9f58089a93982b298bf79e)|CC0-1.0|4|2|1|0|0|
|p02|[mausi-mick/Transistor-Curve-Tracer-MapleMini](https://github.com/mausi-mick/Transistor-Curve-Tracer-MapleMini/tree/17b82407bf2e06e8bbe9b41ab3a96fd154d30c71)|GPL-3.0|10|1|1|0|0|
|p03|[lasselukkari/SerialChiller](https://github.com/lasselukkari/SerialChiller/tree/44b52c536d0a4f749fa36ca420d28bdf17a2f17c)|CC-BY-4.0|9|1|1|0|0|
|p04|[geissdoerfer/shepherd](https://github.com/geissdoerfer/shepherd/tree/942aeb1a521be29e4fa8e1bd2342cd92c7262858)|MIT|4|1|1|0|0|
|p05|[christhechris/CUAVA_HSI_controller](https://github.com/christhechris/CUAVA_HSI_controller/tree/04b47b09cae322fbab6e0d6d0319a5dae61e7e32)|CC-BY-3.0|22|0|0|22|4|
|p06|[pulsar-heavy-industries/phi](https://github.com/pulsar-heavy-industries/phi/tree/3785998efb2f92c87617cc8d7b4ec4253ccec5dd)|MIT|31|0|0|4|0|
|p07|[HangoverMHF/AlienWhoopF7](https://github.com/HangoverMHF/AlienWhoopF7/tree/e45b2bf5bab8e1eef1a10794e72669e2dfdb0005)|CC-BY-SA-4.0|11|0|0|11|0|
|p08|[dustinandrews/Red-Soul](https://github.com/dustinandrews/Red-Soul/tree/abad02cdf4d0bef9180cda5e789f00821aaa76eb)|CC-BY-3.0|6|3|0|0|0|
|p09|[LowPowerLab/Moteino](https://github.com/LowPowerLab/Moteino/tree/0f3083066d601e05bdd0e4688e9d2e32847463b5)|CC-BY-SA-4.0|7|3|0|0|0|
|p10|[imoyer/086-005](https://github.com/imoyer/086-005/tree/bc840517756b142799cf010fc9b01e18a5cde1cb)|MIT|20|3|0|0|0|
|p11|[tbideas/loochi-hardware](https://github.com/tbideas/loochi-hardware/tree/d399c32de9815c506a886760a1adccb0de1335f8)|CC-BY-SA-3.0|32|2|0|0|0|
|p12|[d3scomp/beagle-punch](https://github.com/d3scomp/beagle-punch/tree/9da286ef0f5182359589c5c6f862a4d80073927a)|GPL-2.0|17|2|0|0|0|

48 个单独缺件位置含 4 个严格无模板和 12 个通孔位点，与三故障共用的位置只计一次。以下第一行核验已有文件，第二行从固定提交重新获取到新目录。

```powershell
python -B -X utf8 09_agent/arbscan09/fresh_arbscan.py artifacts/arbscan09/sources
python -B -X utf8 09_agent/arbscan09/fresh_arbscan.py artifacts/reproduce-arbscan/sources --fetch
```
