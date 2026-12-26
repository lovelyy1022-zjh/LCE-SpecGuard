# 用板上连接和器件资料建立支路条件

`loadspice.evaluate(facts, parts, ref, p, role, values, folder)` 接收 field_facts.analyze 的器件事实、无源件字典与待估行。缺失件可传入推断出的两端网络。候选为正数，R 用 Ω，C 用 F，最多 12 个。目标自身的标称、器件库和原件均不作为已知负载。其他器件只采信原理图和 PCB 标称等值、两焊盘与网络一致的 R/C。等值共错仍可能污染相邻支路。电压只解读明确的 3V3、1.8V、+5V 等标注，裸 VIN、VDD 或信号后缀不赋电压。

- `grounded` 表示找到了该支路的阻抗或器件与引脚依据。激励可能取自厂家测试条件。无源 RC 只解时间常数，归一化阶跃无需猜供电。条件不够时返回空结果，不计仿真。
- `condition` 记录已知量、适用情形和假设。所有结果均为设计文件下的局部工况推算。未量测实板电流、布线寄生、温度或负载工作模式。
- `complete` 要求每个候选都有有效测量，且与独立解析式相对差不超过 0.1%。执行失败、缓存异常或交叉检查不符时整组不提供合格值。
- 只有 `grounded && complete && constrained` 才可将 `violations` 用作该假设下的否决依据。无独立限值时保留所有候选，仅比较响应。多个候选可同时成立。诊断用途即使命中明确拓扑也不得据此单独授权写出。
- 每种工况、每组候选一次调用 ngspice。不同候选使用互相电气隔离的节点，各自保留原单位，无比例缩放。缓存按版本和完整数值网表寻址，复用 inverse09 的进程内分片锁、摘要校验和原子写入。`runs` 与 `cacheHits` 按候选计，`batches` 统计本次启动的仿真进程数。缓存仅在实验私有目录使用。返回结果不包含板名、路径、网络名或原始型号文本。

## 可核验条件

|电路|判据与边界|
|---|---|
|I²C 上拉|须同时有 SDA、SCL、同电源与回流引脚。SDA 在 0.4 V 下的灌电流为 (V−0.4)/R并，保守测试上限 3 mA，SCL 不套用该灌电流条件。一般器件限 2 V 以上至 5.5 V 的标准模式假设，已知并联电容给出 30% 到 70% 上升时间下界 ln(7/3)·R并·C，超过 1 μs 才报超限。未知寄生量不补默认值。[TI SLVA689A 第 3 页](https://www.ti.com/lit/an/slva689a/slva689a.pdf#page=3)|
|MAX30105|VDD 标注 1.8 V 且引脚匹配时用专用条件。总线上升限 300 ns，另加 10 pF 数据手册输入电容作对照，但不把它当作物理最小值来否决。供电隔离测试取 215 μs、50 次每秒条件下 600 μA 典型值，LED 供电 5 V 仅为资料条件。记录降至 95% 的时间。[Analog Devices MAX30105 第 2、4、5 页](https://www.analog.com/media/en/technical-documentation/data-sheets/MAX30105.pdf)|
|USB-C 受电端|要求 CC1、CC2 和地脚，另一独立 CC 已有 5.1 kΩ ±20% 下拉，待测端无其他已识别的 R 或器件负载。外部默认供电端取 5 V、56 kΩ，模拟 CC 分压。按无需电流广播识别的被动受电端检查 4.08 至 6.12 kΩ。[ST AN5225 第 10 页](https://www.st.com/resource/en/application_note/an5225-usb-typec-and-power-delivery-technology-stmicroelectronics.pdf#page=10)|
|稳压器输出电容|RP2040 同网 VREG_VOUT、DVDD 取 100 mA 额定压力条件，并联总标称至少 1 μF。TLV700 输出取 200 mA，按 0.1 μF 有效电容门槛筛查标称不足。未核对距离、直流偏压、ESR 或稳压环路。额定电流不是实测消耗。[RP2040 器件资料](https://datasheets.raspberrypi.com/rp2040/rp2040-datasheet.pdf#page=155) 和 [TI TLV700 器件资料](https://www.ti.com/lit/ds/symlink/tlv700.pdf)|
|无源局部电路|仅在已知对臂时计算分压 V·R下/(R上+R下)。低通取升至 1−1/e，高通取降至 1/e，均与 RC 比较。电源两端存在明确并联电阻时，隔离源后降至 95% 的时间为 −ln(0.95)·R并·C总，恒流负载则为 0.05·V·C总/I。上述时间用于对照，未指定目标时无额外筛选。|

LED 缺少明确伏安曲线时不拟合。互连层级、启用状态或总线模式不明确时请保留人工复核。工况覆盖应单列有材料支撑、仅能比较相对响应、可执行数值约束和实际成功仿真的支路数。

## 本地复跑

默认只跑内存样例。使用本机 ngspice 或沿用 inverse09 指定的 `INVERSE_NGSPICE`，设置 `RUN_LOAD_SPICE=1` 启用合成回归。`RUN_LOAD_OLD=1` 只访问旧 field09 的 p05 与 p10，需预先存在对应原始公开副本。开发树根目录执行 `python -B 09_agent/operating09/test_loadspice.py -v`。所有运行产物位于 `artifacts/operating-spice/`。
