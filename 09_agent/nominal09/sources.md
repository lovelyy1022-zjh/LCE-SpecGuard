# nominal09 主组工程来源

本组来自 12 个不同所有者的独立公开 EAGLE 项目。逐项复核 GitHub 公共仓库属性、非 fork 标记和固定版本。重新取得对应提交的 ZIP，核对归档版本和双图、说明、许可共 48 项文件摘要。[来源清单](sources.json)含提交、路径、SHA-256、筛查范围和结构签名。仓库级许可包括 BSD-3-Clause 1 项、CC-BY-SA-3.0 1 项、CC0-1.0 1 项、CERN-OHL-1.2 1 项、GPL-3.0 3 项、MIT 5 项，具体适用范围见各来源，未单独核验嵌入库的再分发权限。本仓库仅存索引和派生统计，原件与故障副本留在本机。

## 排除与筛查

- 使用 [arbscan09 累计排除清单](../arbscan09/fresh_arbscan.py)及[上轮料号专项](../arbscan09/evidence/README.md)接触过的 7 个仓库，包括未通过筛查的工程。合并后排除 6,130 个仓库、3,587 名所有者、4,659 个修订和 12,558 个历史文件摘要。另核对仓库名、主名、设计家族、系列和别名。
- 独立重算 167 份历史几何及布线签名，纳入上一主组的 12 份签名和料号专项全部 7 份板图签名。每板逐一比对 186 份旧签名，组内也排重。相对布局及封装、忽略网络名与位号的焊盘连线任一签名相同即跳过。旋转、重绘、改线的衍生设计仍可能漏过。清单保存了按摘要核验的历史索引，使用 `--verify-history` 可按前轮数据重新构建并比对。
- 按 GitHub 中 EAGLE XML、器件型号、厂家和供料字段检索，并补查旧列表中从未下载过的候选。实际尝试 388 个新仓库，148 个未取得有效归档，45 个缺少同主名的有效双图，169 个未满足结构、许可或排重要求。其余 26 项进入排序。下次应合并本清单全部尝试记录与同轮其他专项来源。
- 每项含原理图和 PCB 文件，最多 64 个已连接位号，4 至 30 个 R/C 位号，至少 4 个符合注入要求。只检查原件结构、供料字段和随板清单，核验每板 20 份主测、4 份独立复检共 288 份输入均不同。未用模型意见或修复成败选板。
- [固定排序](fresh_nominal.py)优先收录存在可复核的位号与料号 CSV 的项目，依次比较严格无模板、可注入的订货号解码命中、有厂家料号的可注入位号、全部订货号解码命中、非重复位置、strictPeer、noClass、无模板通孔、通孔和有厂家料号的全部位号。每个结构指标最多计 4，降序排列。跨仓库同分时先取可注入位置少的工程。同仓库同分按文件主名升序，跨仓库仍同分按 `nominal09-v1/` 与仓库全名拼接后的 SHA-256 升序，顺次排重并取 12 项。

## 原件覆盖

共有 112 个可注入 R/C 位点，含 17 个非重复位置、20 个通孔位置，严格无模板 1 个，来自 1 块板。1 块板有 8 个带厂家料号的可注入位号。旧版解码器在这些位置没有得到足够的订货号匹配，实际抽样与错值恢复另计。

|编号|固定提交|许可|可注入|非重复|严格无模板|可注入且有料号|可注入且能解码|
|---|---|---|---:|---:|---:|---:|---:|
|p01|[sb-ocr/ocreeb-12](https://github.com/sb-ocr/ocreeb-12/tree/87106bf596e9bfff5db5a38b33b7e803f71a3610)|GPL-3.0|5|1|1|0|0|
|p02|[jaycollett/OpenIRBlaster](https://github.com/jaycollett/OpenIRBlaster/tree/6cfd99e35db0502cd068642cf6fc48ec5c4e6d83)|MIT|6|0|0|0|0|
|p03|[zandalman/YUAA_CRD](https://github.com/zandalman/YUAA_CRD/tree/0d4cde1a46c4e114ad2aa787359a977f4a227613)|MIT|19|4|0|8|0|
|p04|[adamkaliszan/FreeRtosOnAvr](https://github.com/adamkaliszan/FreeRtosOnAvr/tree/6ce379eb566f2117ea64819d2b4d6e6c4287f2ad)|GPL-3.0|22|2|0|0|0|
|p05|[emmapowers/hawb](https://github.com/emmapowers/hawb/tree/4842bc880924f385c65211fb47b30584c8ec15aa)|CC0-1.0|5|2|0|0|0|
|p06|[vanvught/h3dmx512-zip](https://github.com/vanvught/h3dmx512-zip/tree/c9d905a294e6e58afad0802d3ca483e717d4b30f)|MIT|7|2|0|0|0|
|p07|[kmod/ee](https://github.com/kmod/ee/tree/d4dbf45214afd84d873f9fdd09b25d2693972018)|CC-BY-SA-3.0|5|1|0|0|0|
|p08|[wangyeee/OpenHardware](https://github.com/wangyeee/OpenHardware/tree/4e725d69d7705a40a0cc4b638c63e90efd8188ed)|BSD-3-Clause|5|1|0|0|0|
|p09|[apollo-ng/PiGI](https://github.com/apollo-ng/PiGI/tree/384bfe5be5d7aecf33e80803b5db012b23a481a7)|CERN-OHL-1.2|12|1|0|0|0|
|p10|[e3b0c442/BBiQ](https://github.com/e3b0c442/BBiQ/tree/cbcf088ed96cd85284c4005b2ce882a99ecb7964)|MIT|9|1|0|0|0|
|p11|[tvelliott/dsp_ice](https://github.com/tvelliott/dsp_ice/tree/3da0ddfb66823c326711484ff188eb53da962f46)|MIT|12|1|0|0|0|
|p12|[DeqingSun/unoDebugTestPackage](https://github.com/DeqingSun/unoDebugTestPackage/tree/31f4f4799afcabcb610c9a327fd278354fee985e)|GPL-3.0|5|1|0|0|0|

48 个单独缺件位置含 1 个严格无模板和 8 个通孔位点，与三故障共用的位置只计一次。以下第一行核验已有文件，第二行从固定提交重新获取到新目录。

```powershell
python -B -X utf8 09_agent/nominal09/fresh_nominal.py artifacts/nominal09/sources
python -B -X utf8 09_agent/nominal09/fresh_nominal.py artifacts/reproduce-nominal/sources --fetch
```

## 随板装配清单

[原始清单一](https://github.com/sb-ocr/ocreeb-12/blob/87106bf596e9bfff5db5a38b33b7e803f71a3610/PCB/BOM.csv)及[原始清单二](https://github.com/jaycollett/OpenIRBlaster/blob/6cfd99e35db0502cd068642cf6fc48ec5c4e6d83/hardware/BOM.csv)都来自与双图相同的仓库和修订。独立复取 CSV 并核对 SHA-256。两份文件属于发布设计随附的采购或装配资料，未核实工厂实装、工单、贴片批次或替代料。主测的 `read_pairs` 只返回原理图及板图字节，清单供独立专项使用。

[读取器](assembly_adapter.py)的 `load(raw)` 只返回带完整型号的 R/C 位号、阻值或容值和料号。电阻按 Ω、电容按 pF。缺少型号、单位不明、非装配标识、异类混排及重复位号会阻断受影响的位号。通过表头、行宽与位号语法检查后才解析数值。结构无法判读时抛出 `ValueError`。读取结果用于提出标称假设，仍需另查封装和额定工况。

供货编码仅精确匹配两项映射。电容型号按物料表包装代码及[三星规格书](https://mm.digikey.com/Volume0/opasdata/d220001/medias/docus/658/CL10B104KB8NNNL_Spec.pdf)核对，电阻的剪带编号与厂商型号见 [DigiKey 料号页](https://www.digikey.com/en/products/detail/stackpole-electronics-inc/RMCF0805JG10K0/6053237)。第二张表的 Part Details 直接读取制造商料号文本，不从相似字符串猜测型号。
