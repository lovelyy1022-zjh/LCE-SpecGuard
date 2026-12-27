# 工作条件与双图缺件预览

输入只含当前损坏副本的 EAGLE 原理图和布局文件。代码不读取答案、历史设计、项目名或模型回复。器件型号与引脚来自工程内的器件定义，电阻和电容分别以 Ω 和 pF 计。输出用位号、固定类别、数值和文献编号，省略网络名、库名和工程路径。

## 调用与判定

- `device_limits.scan(data)` 返回能匹配电路角色的已有元件记录。没有列出某器件时，该器件仍未判定。字段 `measuredNominal` 为两图一致的文件标称值，未接物理仪器。
- `supported` 只在对应连接关系和厂家单一指定标称都成立时为真，`nominal` 给出该标称。只有这类记录能产生 `violation=true`。当前仅 RP2040 USB 串联终端满足自动使用要求。
- `conditional` 表示在给出的工作假设或参考设计下偏离目标，`recommendation` 为参考标称，`hypothesis` 表示对称或预算假设。它们只用于人工复核。尤其要区分器件公差带、有效容量下限与唯一可采购规格。
- `rebuild.propose(data)` 先排除仍有开路或两端值不一致的无源件，再要求恰有一个几何候选。原理图、两个走线末端、焊盘间距、端点网络和朝向必须相符。含定值的定义、镜像证据不足或多解时拒绝。仅复用嵌入的符号与封装几何，不读取原件历史或复制邻件 XML。
- 返回 `(None, info)` 代表放弃本次重建。成功时返回 `(edited, info)`，使用空闲临时位号，重读两个文件，分别校验反向删除能否还原、无关对象指纹、缺口残留和工况。失败时丢弃内存副本。即使几何检查完成，`supported=false` 的预览也应隔离待审。铜皮猜测和通孔候选不能通过本路径。
- 这些检查做网络与静态参数验算。线长、阻抗、器件容差、热特性、采购与制造检查仍由独立环节负责。

## 厂家依据和推断边界

| 场景 | 核验逻辑与出处 |
|---|---|
| RP2040 USB | 连接器与 MCU 的正负引脚按极性对应，四条独立网络，目标支路无额外分支。厂家明确要求串联 27 Ω 并靠近芯片，程序只核对标称与连接。[Raspberry Pi 硬件设计指南 §2.4.1](https://datasheets.raspberrypi.com/rp2040/hardware-design-with-rp2040.pdf#page=12) |
| FT232R 片内稳压 | 3V3OUT 仅接单独对地去耦时，建议 100 nF。若给其他负载供电，跳过此规则。[FTDI DS_FT232R v2.12 §3](https://www.ftdichip.com/Support/Documents/DataSheets/ICs/DS_FT232R_V212.pdf#page=8) |
| PIC18F2455/2550/4455/4550 | 专用 VUSB 对地电容按内部稳压器启用时的 220 nF ±20% 检查。无法从图中读出固件 VREGEN。[Microchip DS39632E](https://ww1.microchip.com/downloads/en/devicedoc/39632e.pdf#page=172) |
| ATtiny43U 升压 | 确认输入电阻、电感、LSW 到 VCC 的整流极性及 VBAT 对地支路。RC 截止频率为 1/(2πRC)。1 kΩ 与 100 nF 对应约 1.59 kHz。性能和面积优先方案建议 100 nF，低成本方案可省略，数据表还列出 680 Ω 的参考值。保留设计选择。[Microchip AVR188 表 8-1](https://www.microchip.com/content/dam/mchp/documents/OTH/ApplicationNotes/ApplicationNotes/doc8206.pdf#page=16)、[ATtiny43U §8.6](https://ww1.microchip.com/downloads/en/DeviceDoc/doc8048.pdf#page=44) |
| Type-C CC | 两条独立 CC，另一支路存在有效对地下拉且未见控制芯片时，假设为无源受电端。5.1 kΩ ±20% 适用无电流能力识别的电阻方案。带识别的方案公差更严，排除在本规则外。[ST AN5225 表 6](https://www.st.com/resource/en/application_note/an5225-usb-typec-and-power-delivery-technology-stmicroelectronics.pdf#page=10) |
| I²C 上拉 | 要求同一器件分立 SDA 和 SCL 引脚、带数字的明确电源网。按大于 2 V、3 mA 下 0.4 V 估算最小阻值。标准、快速模式分别用 1000、300 ns 除以 0.8473 R，再与 400 pF 取小，得到可承受的总线电容上限。实际负载及灌电流未知，邻线同值只作假设。[TI SLVA689A 公式 1、6 和表 2-1](https://www.ti.com/lit/an/slva689a/slva689a.pdf#page=3) |
| 晶振负载 | 晶体两端与控制器振荡脚共同确认。仅计算两电容串联部分，负载还需加寄生电容。缺少晶体目标负载、杂散参数和起振裕量时，同值只作假设。[ST AN2867 §3.3](https://www.st.com/resource/en/application_note/an2867-oscillator-design-guide-for-stm8afals-stm32-mcus-and-mpus-stmicroelectronics.pdf#page=12) |
| TLV700 稳压 | 汇总同网并联输出电容。厂家要求有效容量至少 0.1 μF，ESR 低于 200 mΩ。标称达到门槛仍需核实偏压和温度降额。[TI TLV700 数据表第 13 页](https://www.ti.com/lit/ds/symlink/tlv700.pdf#page=13) |
| WP7113ID LED | 电阻和 LED 构成方向明确的电源到地串联支路。只在 25 °C、10 mA 测试点估算电压余量，使用典型 1.9 V 与最大 2.3 V，避免把正向压降当作常数外推实际电流。[Kingbright WP7113ID v14A 第 2 页](https://www.kingbrightusa.com/images/catalog/SPEC/WP7113ID.pdf#page=2) |
| ISP 复位 | 复用 `limits09/recover_slot.py`。低电平灌电流 1 mA、漏电 25 µA、释放后至少达到电源电压 90% 是人为预算。按裕量挑选 E12 预览值，同时列出可行值数量。 |

## 本地验证

运行 `python -B -m pytest -p no:cacheprovider -q 09_agent/loop09/test_devices.py`。合成测试覆盖双图缺件重建、反极性、断开焊盘、误接支路、参数区间和假设边界。旧 limits09 工程只作开发回放，统计每个项目一张正常板以及每处单缺件一次。正常板去重 12 张，共 7 条工况记录，硬告警与新增预览均为 0。48 处单缺件中，ATtiny43U 的 VBAT 电容建议及 ISP 复位上拉假设各生成一份预览，均通过旧版独立等价核对，自动放行 0 份。其余候选缺乏唯一几何、双端证据或可支持的功能角色。这些结果与新组盲测分开。
