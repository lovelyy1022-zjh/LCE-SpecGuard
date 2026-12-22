# 模拟电路、电源网络与副本修复 · 2026-12-22

**60 个新合成电路全部判对，检出 30/30，自动修复 22/30。** 其中 5 个锁定，3 个有多种合格替换值。另用 4 个独立公开工程做定向回归，26 个注入的数值错误全部恢复到原始文件，13 个干净对照均保持不变。

## 本机留出组

[测试前冻结的提交](https://github.com/lovelyy1022-zjh/LCE-SpecGuard/commit/6d5f0fd3062129f1a19163cdb199333e12cae41d)含[协议与摘要](freeze.json)、[样本生成器](fixtures_analog.py)、[实测程序](trial_analog.py)和[评分器](score_analog.py)。[封存后统计](paired.json)将模型与数值引擎分开。

|方法|准确率|缺陷检出率|误报|一对两侧都答对|
|---|---:|---:|---:|---:|
|线性网络求解与容差复核|60/60 · 100%|30/30 · 100%|0|30/30|
|本机 Qwen3 1.7B 独立判断|30/60 · 50%|0/30 · 0%|0|0/30|

每对只改变一个元件值。30 种拓扑按 5 类各 6 对，排除历史 148 张板及 1,271 条请求。事先用独立解析公式确认标签平衡和单点变更。实测不读取标签，预测和副本封存后再复核。Ollama 0.40.3，温度 0，种子 42，上下文 2048，关闭思考，预热后 60 次正式请求，0 重试，0 个格式错误，累计 155.67 秒。模型未看到替换清单或求解结果，所有回答均为合格。上轮测试为数字逻辑，本次为模拟网络，不作跨任务增量比较。

|检查类别|正确|检出|修复成功|未修改原因|
|---|---:|---:|---:|---|
|带负载分压|12/12|6/6|5/6|锁定 1|
|RC 幅值比|12/12|6/6|5/6|锁定 1|
|恒流负载供电压降|12/12|6/6|5/6|锁定 1|
|稳压器输入余量|12/12|6/6|2/6|锁定 1，多解 3|
|串联电阻功耗|12/12|6/6|5/6|锁定 1|

自动修复覆盖全部故障的 **73.33%**，允许修改的故障中成功 **22/25 · 88.00%**。每类固定有一对不允许改件，比例受这一设计影响。未发生对合格样本或锁定元件的误改。3 个多解样本 a01b、a16b、a25a 的 1.2 Ω、4.8 Ω 都满足现有余量要求，程序列出两者复检结果并停止写入。

[线性网络引擎](analog_net.py)按节点列方程，支持理想电压源、恒流负载、线性电阻和电容。DC 下电容开路，单频 AC 下用复导纳求解。分压与滤波的基础原理见[分压电路](https://www.allaboutcircuits.com/textbook/direct-current/chpt-6/voltage-divider-circuits/)和[低通滤波](https://www.allaboutcircuits.com/textbook/alternating-current/chpt-8/low-pass-filters/)。稳压余量按输入端电压减目标输出和给定压差计算。没有模拟器件非线性、热反馈、开关瞬态或多频稳定性。

对标称值和所有非零容差的端点组合计算上下限，最多 10 个容差元件。4 个故障只在容差端点越界。合成题按已知电路结构独立计算串并联、RC、恒流压降和功率，修复前后与节点法的最大绝对数值差小于 5×10⁻¹⁴。复杂网络内部极值仍可能不在端点。

## 独立真实工程副本

[外部版本清单](boards.json)固定仓库、提交、文件名和八份文件的 SHA-256。原理图从库、器件、门、引脚映射到焊盘，再与 PCB 信号表核对。下表统计已连接的焊盘记录，不包含未分配网络的焊盘。

|来源|匹配焊盘|选定检查|故障检出并修复|干净对照|
|---|---:|---|---:|---:|
|[Adafruit PowerBoost 500 Basic](https://github.com/adafruit/Adafruit-PowerBoost-500-Basic-PCB/tree/ce7199be2eb4bc33deb4a0a9f407b9dc05df20ea)|74|D+ 和 D− 的分压电阻|8/8|4|
|[Adafruit INA219 STEMMA QT](https://github.com/adafruit/Adafruit-INA219-Current-Sensor-PCB/tree/f7ef6a540648572549d64ff2b9b1932f17173e40)|50|分流电阻功耗与旁路电容|4/4|2|
|[SparkFun MCP4725](https://github.com/sparkfun/MCP4725_Breakout/tree/669e8aeca5987b5b91f3b7a623907a0f53e6e9fd)|26|上拉支路与旁路电容|6/6|3|
|[SparkFun LiPo Fuel Gauge](https://github.com/sparkfun/Lipo_Fuel_Gauge/tree/e3e707c39049de7c6ebeac7bd36e45bb6d1290e3)|38|电池采样与供电 RC 支路|8/8|4|

[实际回归数据](projects.json)来自 13 个选定位号，每个分别注入一个偏高值、一个偏低值，再做一次未改动对照。原始板只读，错误同时注入副本 .sch 和 .brd 的 value 字段。[检验工况](project_trial.py)包括 5 V 空载分压、1 A 分流、10 Ω 等效激励下的旁路响应、上拉端接 3.3 V 并施加 0.2 mA 下拉，以及给定频率的 RC 响应。这些是回归用假设，未对原板作产品合格判定。

[修复流程](eagle_copy.py)根据指定支路和含原值的三档候选表求解。仅允许改选定的值字段，必须有唯一可行替换。临时目录内双文件写入后重新解析、重算、核对网络和非目标字节，全部通过再发布新目录。评分独立比较原始双文件，26 次恢复均逐字节一致。故意使提交前复检失败时未发布任何半成品。此项验证已知位置上的值纠错，不包含自动定位任意整板故障、改变布线或编辑器内 ERC/DRC。原始板和测试输出只保存在本机。

## 使用

在开发分支根目录执行。所有输出目录都需尚未存在。前两条演示生成样本、查看多解候选，第三条演示在新目录执行唯一解并重读复检。

~~~powershell
Set-Location 09_agent/analog09
python -B -X utf8 trial_analog.py examples ../../tmp/analog-cases
python -B -X utf8 repair_review.py ../../tmp/analog-cases/a01b.json
python -B -X utf8 repair_review.py ../../tmp/analog-cases/a02b.json --repair-copy ../../tmp/analog-repair
python -B -X utf8 -m pytest -q -p no:cacheprovider test_analog.py
~~~

输入 JSON 的 rails 指定已知电位，GND 取 0。loads 是节点流出的电流。parts 按位号描述 kind、nodes、value 和相对容差 tol，使用 Ω、F、A、V、W、Hz。checks 定义受检节点或电阻及限值。allow 仅列允许替换的位号和值，空对象锁定全部。最多 32 个候选，只做一次单元件替换。无唯一解时保留原值，返回原因。

复现外部工程时，按上表顺序将含固定提交的四个本地 Git 仓库路径传给 [stage_boards.py](stage_boards.py)。从本地 Git 对象读取指定 XML，校验后才创建目录。下例中 v00 是第一组故障副本，复核入口只接受与固定版本相符的指定值变动。

~~~powershell
python -B -X utf8 stage_boards.py ../../tmp/sources PowerBoost INA219 MCP4725 FuelGauge
python -B -X utf8 project_trial.py ../../tmp
python -B -X utf8 project_trial.py ../../tmp --replay
python -B -X utf8 repair_review.py ../../tmp/eagle/v00 --board 0 --ref R9 --repair-copy ../../tmp/board-checked
~~~

持有本机封存资料时，使用 `score_analog.py <私有目录> <冻结摘要>` 重算主实测。原有数字逻辑图推理见 [graph09](../graph09/README.md)。
