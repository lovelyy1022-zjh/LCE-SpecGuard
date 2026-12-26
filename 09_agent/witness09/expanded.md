# 耦合仿真扩展

从 `09_agent` 运行 `python -B witness09/test_expanded09.py` 验证准入条件和失败路径。实际求解需要 ngspice。输入是配对 EAGLE 副本和经 `power09.power.models` 校验过的六组模型卡，接口沿用上轮解析器。

```python
from pathlib import Path
from witness09.expanded import simulate
from power import electrical_data, models, parse_pair

def replay(source_dir, model_dir, stem):
    raw = {ext: (Path(source_dir) / f"{stem}.{ext}").read_bytes()
           for ext in ("sch", "brd")}
    return simulate(electrical_data(parse_pair(raw)), models(Path(model_dir)))
```

## 模型与计数

1. 先运行原 `power.coupled`，保留原有 R、C、MOS、二极管、稳压器、激励和测点。增量模型只接纳有 PCB 封装且原理图到板端的已分配焊盘网络逐一匹配的器件。这里核对的是网络分配，实际铜箔导通仍需布线分析。新增器件与原有电路同一次瞬态求解，保留同一节点编号。缺模型、模型漂移、求解或测量失败抛出异常。
2. 对单门、多焊盘 IC，要求有明确的供电、地和两条以上独立功能信号。按引脚识别串行总线、SPI、UART 或双桥逻辑控制口。只对选定的逻辑电源和引脚建模。电源负载在标称电压下为 1 mA，13 µs 起变化至 4 mA，持续 1 µs，边沿 10 ns。电流与当前端电压成正比。每条接口线额外并联 5 pF 对地电容。该组值是可复现的负载扰动假设，不来自各芯片手册。未覆盖通信协议、内部逻辑、模拟前端、电机输出及其他未识别的电源域。连接器、纯导线和测试点不加虚拟负载。
3. 对独立四路电阻排，要求四组完整、各有两端、标称阻值可解析，按四个实际电阻加入原网络，位号只计一次。其余缺资料器件仍在 `untested`。增量接口要求对应电源轨有有效电压，且相对基线至少一个采样点出现大于 1 µV 的可观测响应。
4. `used` 按位号计，含局部代理模型。`added` 为新增位号，`interfaces` 给出其电源与信号。分母沿用原 `features` 中有焊盘映射和网络分配的位号。`extraDropMv` 记录基线减扩展模型的轨电压，按 2.8 µs、13.9 µs 排列，表示整板联合扰动，不能拆成每颗芯片的实测功耗。`weak` 仍按原接口门限计算。

## 上轮开发回放

在 net09-20261226 的 p0 至 p11 原板副本上用 WSL ngspice 44.2 运行上述接口。12 板共 192 个有网络映射的位号，原 102 个，扩展后 114 个，53.13% → 59.38%，增加 6.25 个百分点。其中 10 个串行接口代理、1 个双桥逻辑代理、1 组四路电阻排。p7 的 VDD 未直接映射到可建模电源，p11 为扩展板接口，两板保持原覆盖。12 板的扩展求解均未触发弱电平判据。

这些数字仅用于开发回放。独立留出组由本轮评测另行记录。
