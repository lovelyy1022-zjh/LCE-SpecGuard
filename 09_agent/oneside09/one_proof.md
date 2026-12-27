# 逐件遮值与单侧厂家料号复核

建议先把证据用于局部候选验收。历史回放中，11 次同步错值判断都与原件一致，只有 10 个独立位置。上一轮放行的 4 份误修仍未触发本模块的标称冲突，需要另做未标注支路检查。

## 已解封工程上的开发回放

固定输入为 [branchwise09](../branchwise09/README.md) 的 12 个历史工程。开发时已查看这批工程及其原件。离线回放对 240 份主测副本及旧回执逐件运行 `one_proof.infer_all`，先从副本判定，再读原件给命中位置计分。以下结果只用于开发验证，不回填历史盲测，也不计入新留出组。没有新增模型调用。

| 历史范围 | 结果 |
| --- | --- |
| 逐件复核 | 240 份副本，2,500 个识别出的双端 R/C 实例 |
| 同步错值 | 72 处中发现 11 处唯一冲突，11 处标称均与原件一致。此前的成对料号规则在该组未确定标称 |
| 单侧来源 | 10 处，分布在 3 个工程的 9 个不同位号。另 1 处来自成对来源 |
| 去重 | 两类合计覆盖 4 个工程、10 个不同位号。其余 61 处未取得唯一依据 |
| 仅改该标称并在内存重读 | 11/11 仍得出相同的唯一标称，两端一致且冲突解除。没有把这一项当作整板修复 |
| 正常对照 | 36 份、393 个 R/C 实例，69 项取得唯一标称，0 项同步错值冲突。另有 9 项身份异议，来自同一工程的 3 个位置及其表示变体 |
| 其他位置 | 240 份主测中，未注入同步错值的位置触发 0 项标称冲突。全部局部阻断项为 55 条，按位置和副本累计，含未注入前已存在的属性问题 |
| 上轮实际放行结果复查 | 17 份正确修复和 4 份误修中，均未出现新的标称冲突。误修涉及的 3 个不同同步错值位置都缺少受信料号 |

上轮[事后统计](../branchwise09/publish_coverage.py)中的 12 次单侧试解只考察编码。这里要求实例、封装、网络和独立支路依据共同通过，并增加了可读的厂家编码格式，受理集合有变化。

## 接口与放行边界

`infer_all(state, wide=None, trials=())` 读取含 `sch`、`brd` 两份字节的当前工程。沿用旧解析缓存。对每个识别出的双端电阻或电容，单独清空当前值和库标记，再用其余支路做功能核对。引擎在核对结束后比较该位号两端实装值。模型的估计或候选列表只保留为对比信息。

- `unique=True` 返回 `q`，电阻用 Ω，电容用 pF。`single=True` 仅标记已经通过的单侧身份。单侧包括仅有一侧带完整厂家和料号的情形。两侧都有相同的完整身份时仍需核对封装及适用的电气条件，沿用原有成对来源路径，不额外要求单侧选择码。
- `conflict=True` 需要有唯一标称，且两端现有值可读、一致、连接完整，同时与推断值不同。只允许尝试改副本。修复后须再次验收 `unique`、实际值等于 `q`、无冲突，还要通过外层网络及未选对象复核。
- `block=True` 与 `unique=True` 互斥。实例料号或厂家相互冲突、选中技术版本的料号相悖、可识别的封装或焊盘尺寸不符、独立选择码不符、适用的工作条件相悖时，保留该位号的异议。上层可以据修改范围隔离。该字段不等于同步错值报警。
- 字段缺失、未知封装、无法绑定、重复料号缺少复核、未确认工作条件等情形不据此改值。保留 `q=None`。原因和证据使用固定标签，省略实例料号、源网络名及私有属性。
- 缺件试插使用保留临时位号或同位号的 `missing=True` 试验记录，排除候选自行附带的物料信息。若外层自行起名，务必传递该标记。旧规则中由处理器和连接器两路引脚直接确定的 USB 终端规格仍可独立生效。

## 如何核对证据

**物料来源。** 至少一个实例同时具有明确厂家和料号。处理通用属性别名、厂家全称和受支持的连字符形式。只在库技术版本下出现的料号、默认 VALUE、VALUE_PART、描述和分销商 SKU 不能启动定值。带有冲突料号的选中库项可否决实例。仅含厂名且没有料号的库默认字段不能覆盖已明确的两侧身份。重复料号不会增加票数。其他位置必须能绑定到同样的值，而且两图的实装值和网络均须一致。

**封装。** 先核对两个文档的实例、选中器件、库和焊盘。再识别 R/C 前后缀、英制与公制双标、显式 Metric、常见 IPC 和手焊名称。两个表贴焊盘必须同层、轴向可识别且不相交。中心距取器件长的 0.70 至 1.36 倍，沿轴焊盘长取 0.22 至 1.00 倍，横向宽取器件宽的 0.45 至 2.20 倍。这些范围用于筛查明显不符，制造验收仍需核对实际焊盘图与公差。[Yageo RC 外形表](https://yageogroup.com/content/datasheet/asset/file/PYU-RC_51_ROHS_P#page=4)和 [TDK 尺寸编码](https://product.tdk.com/en/system/files/dam/doc/product/capacitor/ceramic/mlcc/catalog/mlcc_partnumber_description_en.pdf#page=1)给出本体基准。

**单侧核对。** 除了独立的硬性 USB 引脚规格，单侧需要原理图实例所选技术、器件或固定系列明确编码同一数值，并再匹配一项下述支路证据。选择码和料号可能同源，因而只用来绑定配置。旧版[器件规则](../loop09/devices.md)和[标称推理](../branchwise09/nominal.md)仍负责适用的反算边界、条件异议与其他引脚依据。

| 支路 | 复核条件与厂家依据 |
| --- | --- |
| 双通道电平转换 | 同一侧供电和两个不同通道，配对电阻的两端值一致。按使能状态下内部 10 kΩ 与外部并联计算等效值。两只 10 kΩ 并联得到 5 kΩ。未推断固件使能状态或总线裕量。 [TI TXS0102 §7.3.5](https://www.ti.com/lit/ds/symlink/txs0102.pdf#page=17) |
| 降压电源 | 从开关脚经电感追踪到输出，复核分压另一臂的料号和实装值、反馈表、20 至 68 µF 标称电容组及对应电感范围。以 0.765 V 典型反馈电压估计输出，33.2 kΩ 与 10 kΩ 计算得 3.3048 V，对应 3.3 V 应用配置。自举电容单独核对 VBST 与 SW。 [TI TPS56x209 表 2 及 §6.5](https://www.ti.com/lit/ds/symlink/tps562209.pdf#page=14) |
| 电压检测 | 使用 [Microchip MIC842](https://ww1.microchip.com/downloads/aemDocuments/documents/OTH/ProductDocuments/DataSheets/20005758A.pdf#page=5) 的 1.24 V 典型基准，另一臂必须有对应料号，检测源连接同地的 [TI TPS22917](https://www.ti.com/lit/ds/symlink/tps22917.pdf)。只检查估计切换点落在负载开关的 1 至 5.5 V 工作范围内。 |
| 转换器、稳压器与电源电容 | 核对 [TPS63900](https://www.ti.com/lit/ds/symlink/tps63900.pdf#page=20) 的单只 22 µF 输出及 2.2 µH 电感、[TPS7A05](https://www.ti.com/lit/ds/symlink/tps7a05.pdf#page=6) 的 1 µF 输入和输出配对，或同一芯片供电与地之间同封装同值的并联支路。未估计实际直流偏压降额。 |

通用芯片族名含通配符时，限定为可从相同引脚、实例和 PCB 订货字段消除歧义的受支持型号。工作条件提供交叉核对，不能单独证明全部原始设计参数。新增编码子集可核对 [Panasonic ERJ GE](https://na.industrial.panasonic.com/products/resistors/smd-chip-resistors/series/57490/model/60469)、[Vishay CRCW HP](https://www.vishay.com/docs/20115/crcwhp.pdf#page=3)、[Murata GCM](https://www.murata.com/-/media/webrenewal/tool/library/common-pdf/static-model/component-list-s-mlcc-2608.ashx?cvid=20260827010000000000&la=en#page=22)、[KEMET X7R](https://content.kemet.com/datasheets/KEM_C1090_X7R_ESD.pdf#page=2) 和 [TDK 编码手册](https://product.tdk.com/en/products/common/pdf/mlcc_partnumber_description.pdf)。

## 离线复核

在仓库根目录执行第一条合成测试。第二条只读取 `artifacts/branchwise09/run1` 的历史副本、校验文件、旧回执和评分账本。所有改值均在内存进行。

```powershell
python -B -X utf8 -m pytest -p no:cacheprovider -q 09_agent/oneside09/test_one_proof.py
python -B -X utf8 09_agent/oneside09/test_one_proof.py
```
