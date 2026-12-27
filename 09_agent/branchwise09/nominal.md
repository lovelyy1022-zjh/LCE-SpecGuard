# 标称值唯一性与同步错值复核

本模块用于判断已连接的两端 R、C 器件或插入预览是否有独立标称依据。判定范围限于当前文档中的器件、引脚和物料标记。位置与布线正确性、未选对象、仿真和最终放行由外层流程另验。

## 历史开发回放

在上一轮 [intentpair09](../intentpair09/README.md) 的 12 个已解封工程中，先用副本和旧模型回执推断，再查原件计分。没有新增模型调用。这里的数字反映模块单独判断能力，不纳入本轮盲测。

| 历史输入 | 数量 | 至少一个候选值 | 有唯一依据 | 高置信冲突 |
| --- | ---: | ---: | ---: | ---: |
| 原理图及 PCB 同步错值 | 72 | 71 | 6 | 6 |
| 已插入双端缺件的 B 版预览 | 22 | 15 | 0 | 0 |
| 36 份无注入对照中的 R、C 实例 | 537 | 未统计 | 15 | 0 |

6 个冲突的推断值均与原件相符，覆盖 1 个工程的 4 个不同位号。另有一处原件的电阻料号标注 0201，实际工程使用 0603，拒绝将该料号用于定值。对照有 3 种表示形式，15 条唯一依据来自同一板的 5 个位置。重复副本不能当作 15 个独立器件。插入预览的 22 份只包括上轮真正插入器件的情形。全部 120 份双端缺件中，上轮尚有 98 份未插入。

## 判定流程

1. `infer(data, ref, wide=None, trials=())` 对单个位号求解。`infer_all(data, wide=None, trials=())` 批量返回位号到同结构结果的映射。解析缓存键为两份 XML 的完整字节，至多保留两张板。每张板一次建立元件、库、技术版本、封装和器件引脚网络索引。
2. 对齐原理图实例与 PCB 实体。两侧的库、封装、两个有效焊盘和网络必须匹配。变体、断脚、歧义绑定或料号与封装冲突均暂停。两域厂家和料号一致时按一份订单依据处理。厂家不能确认、只在一侧出现或只在库里出现时不能单独定值。普通器件名、封装尺寸、料号残片、供应商编号、待检 VALUE 均不作真值。
3. 先遮住待验标称和库名称，按芯片引脚和拓扑建立同功能假设。复用上一轮的 [器件条件](../loop09/devices.md)、成对上拉、晶振、电阻阵列等规则。模型估计和竞争预测只增补候选。即使某个候选是唯一预测、唯一通过采样的值，仍须另有对应规格才能排除未枚举值。
4. 终端电阻只在 RP2040 的 USB_DP 和 USB_DM 分别通过独立电阻接向同一 USB 连接器同极性端子时应用 27 Ω 规格。要求对侧支路完整、无额外并联支路，检查交叉接线和网络异议。两项规格不一致时无唯一解。 [RP2040 硬件设计指南，第 12 页](https://datasheets.raspberrypi.com/rp2040/hardware-design-with-rp2040.pdf#page=12)
5. 专用于 LM5069 TIMER 到 GND 的单只电容，按典型 4 V 门限和 5.5 µA、85 µA 充电电流分别计算插入和故障定时。330 nF 对应约 240 ms、15.53 ms。未给出独立目标时长时，时长只用于对比候选。 [TI LM5069 手册](https://www.ti.com/lit/ds/symlink/lm5069.pdf#page=13)
6. 预览使用的保留临时位号和带缺件标识的假设不能借自身填入的料号证明自身。若外部调用者改用其他位号且复制了采购属性，需在 `trials` 中传入同位号的 `missing=True`，并另验属性来源。

`unique` 表示有一项排他规格通过复核，`q` 用 Ω 或 pF 表示，无解为 `None`。`comparable` 表示两端现有值可读且一致。仅在能比较并且与确定值不同时标记 `conflict`。验收必须同时检查候选值与 `q` 一致、`comparable` 成立且无异议。候选及排除理由在 `alternatives` 中。标签和原因只输出通用分类，不输出工程原始料号。

## 可核查的厂家编码

解析器只接受列明系列中的受限格式，核对厂家、英制封装和显式值字段。匹配不验证库存、耐压、精度、料号真伪或采购可替代性。

- 电阻覆盖 [Yageo RC](https://www.yageogroup.com/component-documentation/download/specsheet/RC0603FR-0747KL)、[Vishay CRCW](https://www.vishay.com/docs/20035/dcrcwe3.pdf)、[TE CRGH](https://www.te.com/en/product-9-1879494-7.html) 的 R/K/M 编码和 [Panasonic ERJ](https://industrial.panasonic.com/cdbs/www-data/pdf/RDA0000/AOA0000C304.pdf#page=2) 的四位电阻码。
- 电容按 pF 的有效数字和倍率解释，支持 [Vishay VJ](https://www.vishay.com/docs/45067/mlccpnorderinfo.pdf)、[TDK C](https://product.tdk.com/en/products/common/pdf/mlcc_partnumber_description.pdf)、[Murata GRM](https://www.murata.com/-/media/webrenewal/tool/library/common-pdf/static-model/component-list-s-mlcc-2506.ashx?cvid=20250805040438000000&la=ja-jp#page=179)、[Samsung CL](https://www.samsungsem.com/global/newsroom/news/view.do?id=59) 和 [Yageo CC](https://yageogroup.com/download/specsheet/CC0603KRX7R9BB104)。

## 离线复核

在仓库根目录执行。首条使用合成样例，第二条只读取已有的 `artifacts/intentpair09/run1`，需要原始回执和副本。

```powershell
python -B -m pytest -p no:cacheprovider -q 09_agent/branchwise09/test_nominal_proof.py
python -B 09_agent/branchwise09/test_nominal_proof.py
```
