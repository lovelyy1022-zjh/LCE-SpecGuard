# 支路角色与带条件的候选筛查

`role_spice.identify(facts, parts, ref, p)` 从两端网络、相邻器件、稳压器型号和引脚识别角色。缺件可用已有几何证据合成的两端行。该接口不读取目标行的原标称。返回 `role`、兼容旧接口的 `mapped` 以及简短 `evidence`。只有明确的推荐或指定标称才给出 `preferredSI`。并联电容或共用稳压器存在归属歧义时不指派单只电容的推荐值。

|识别结果|旧角色|依据|
|---|---|---|
|regulator_input、regulator_output|decoupling|器件型号、独立输入和输出引脚、同一地网|
|cross_rail|diagnostic|两端都是明确标压的电源轨|
|i2c_pullup、usb_rd|pullup、pulldown|成对引脚和电源证据，USB-C 下拉还需另一 CC 支路|
|decoupling、bulk、filter、coupling、timing|同名|电源旁路、储能脚、RC、交流负载、振荡器引脚|
|pullup、pulldown、divider、series、led|同名|电源/地与信号、对臂、接口、指示灯邻接|
|unknown|diagnostic|缺乏可靠的角色依据|

`evaluate(facts,parts,ref,p,role,values,folder)` 沿用 [operating09 的 SI 单位、摘要与计数约定](../operating09/conditions.md)。直接关系不明确时回到上一版。ngspice 联合运行每组独立子电路，解析计算与实测响应的相对差须在 0.1% 内。失败整组不返回可用值。只有 `grounded && complete && constrained` 时才有相应工况下的数值筛查。输出中的 `condition` 区分额定条件、局部探测和假设。仿真与缓存均以候选值计数，每次调用只输出匿名支路信息。

## 供电和储能

针对同一对网络，累加两端一致、可解析的并联电容，剔除目标本身。以 1 mA 增量电流对理想电容组充电，测上升 10 mV 所需时间 t=C总·ΔV/I。这里的电流和电压是校验激励。电容条件能约束的是网络总量，单个元件的用途、距离、偏压折减、ESR 和闭环稳定度仍须另行检查。不同电源节点、混合型号及不明确的电容组不强加单值。下列器件资料供复查。

- [AP7312 第 2 页](https://www.diodes.com/datasheet/download/AP7312.pdf#page=2)要求输入至少 1 µF，输出旁路指定 1 µF。只把输入下限作总量筛查。
- [AP2127 第 12 页](https://www.diodes.com/datasheet/download/AP2127.pdf#page=12)推荐输入 1 µF。输出采用全温度范围、低 ESR 的 X5R/X7R 陶瓷电容配置，按该配置的 1 µF 起点筛查。缺少介质信息时，此限制只对所列假设成立。
- [MIC5225 第 4.3 节](https://ww1.microchip.com/downloads/aemDocuments/documents/APID/ProductDocuments/DataSheets/MIC5225-Ultra-Low-Quiescent-Current-150mA-MicroCap-Low-Dropout-Regulator-DS20006683.pdf#page=9)要求输出至少 1 µF，同时明确对 1 µF 陶瓷电容优化。[MCP1700 第 13 页](https://ww1.microchip.com/downloads/aemDocuments/documents/APID/ProductDocuments/DataSheets/MCP1700-Data-Sheet-20001826F.pdf#page=13)的 1 µF 最小输出电容不产生标称建议。
- [AP2112 第 1–2 页](https://www.diodes.com/datasheet/download/AP2112.pdf)的 1 µF 应用图只作参照。有明确输出电压时单独模拟关断后的 60 Ω 放电，记录下降 5% 的时间。[TLV743P 第 4 页](https://www.ti.com/lit/ds/symlink/tlv743p.pdf#page=4)推荐输出 1 µF 改善瞬态，仅作候选建议。
- [RP2040 第 155 页](https://datasheets.raspberrypi.com/rp2040/rp2040-datasheet.pdf#page=155)稳压器输入、输出分别要求就近 1 µF。沿用前版 RP2040 输出、[TLV700 输出](https://www.ti.com/lit/ds/symlink/tlv700.pdf)和 MAX30105 的已知条件。电气网络总量充足不能验证放置距离。

## 跨轨与接口

- [TI SLVA689A 表 2-1](https://www.ti.com/lit/an/slva689a/slva689a.pdf#page=3)给出标准模式测试条件。带 BSS138 的 SDA 通路要求源极侧已知 SDA/SCL 配对，栅极接低压轨，两个电压均明确且满足 2 V < V低 < V高 ≤ 5.5 V。假设管子导通、只有一个 3 mA 灌电流端，两个节点均需低至 0.4 V 以内。基于基尔霍夫定律，两个上拉支路的最小总电流为 Σ(V轨−0.4)/R。若已超过 3 mA 则此配置不满足该工况。未建立 MOSFET 寄生、VGS 裕量与完整时序模型。选用复用引脚时假设配置为 I²C。
- 跨两条明示电压轨的电阻只测静态压差电流 |V高−V低|/R，无额外限值。未知电压不补 3.3 V。跨轨电容只标识连接性质。
- [RP2040 第 13 页](https://datasheets.raspberrypi.com/rp2040/rp2040-datasheet.pdf#page=13)指定 USB 两线串接 27 Ω。必须匹配同极性的芯片和接口引脚。用 1 mA 探测压降并核对标称，不推断眼图。USB-C 被动终端沿用[原检查](../operating09/conditions.md)。
- 资料规定与原板标称可能冲突。标称反推、目标支路通过、原板电气等价须分别计分。

## 离线回归

在开发副本根目录运行 `python -B 09_agent/roles09/test_role_spice.py -v`。默认无网络与模型调用。指定可运行的 ngspice 或沿用 `INVERSE_NGSPICE`，设 `RUN_ROLE_SPICE=1` 跑合成电路，`RUN_ROLE_OLD=1` 增加已使用过的 field09、operating09 工程。仿真临时目录在测试结束时自动清除。
