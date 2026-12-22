# 非线性开关、跨工程故障试验与嘉立创局部布线

五个此前未参与开发的公开 EAGLE 设计共生成 58 份副本。**严格还原 30/53（56.60%）**。30 次成功全部来自原理图仍可作为正确依据的 PCB 单侧故障。双文件同时改错时，电气测试检出 8/18，未自动还原任何一份。下一步应为此类问题提供可信 BOM 或独立电气观测量。

## 跨工程实测

先[锁定工程版本、故障类别和计分口径](protocol.md)，检查源文件格式和引脚映射，再[冻结输入、推理代码和评分器](https://github.com/lovelyy1022-zjh/LCE-SpecGuard/commit/6782e03f7cc3309dc1f744db3631636b0f8644b1)。这五个工程与以前的四个工程没有重合。开发时看过文件结构、元件与网络，评测覆盖新工程上的已知故障类别。没有针对单个工程或位号的修复表。审查入口拿不到注入位置、类别、健康原件或项目编号。所有 118 个样本从原文件重新生成并复跑，两轮逐项结果和输出摘要一致。

| [版本清单](boards.json) | 接入仿真的阻容 | 仿真涉及的有网器件 | 故障板检出 | 设计严格还原 |
|---|---:|---:|---:|---:|
| [SparkFun 双向电平转换](https://github.com/sparkfun/Logic_Level_Bidirectional/tree/5abaf6fa3b2a42696c7ace98af2d68c9b5e9780c) | 8/8 | 12/14 | 8/9 | 6/9 |
| [Adafruit MOSFET Driver](https://github.com/adafruit/Adafruit-MOSFET-Driver-STEMMA-PCB/tree/ea11049753a79330cc2651df233909c0191a5af4) | 2/4 | 2/14 | 8/11 | 6/11 |
| [Adafruit MCP9808](https://github.com/adafruit/Adafruit-MCP9808-Breakout-PCB/tree/5a46deacf915eeeb5fcafd82e214ce162bf4a464) | 6/6 | 6/8 | 9/11 | 6/11 |
| [SparkFun TMP102](https://github.com/sparkfun/Digital_Temperature_Sensor_Breakout_-_TMP102/tree/36ba5a6a268163e38cb3e0a89b786ba80f15c143) | 4/4 | 4/7 | 9/11 | 6/11 |
| [Adafruit BME280](https://github.com/adafruit/Adafruit-BME280-Breakout-PCB/tree/93e2b97928ba906ba19b265e9f2d0024d29472f0) | 7/7 | 9/13 | 9/11 | 6/11 |
| 合计 | 27/29 | 33/56 | 43/53 | 30/53 |

覆盖率按五份原样对照中的不同器件位号汇总。共核对 167 个原理图引脚至焊盘的连接点。33 个进入局部 SPICE 测试的器件包括 22 个电阻、5 个电容和 6 个 MOSFET。**整板有网器件仿真覆盖率为 58.93%，阻容仿真覆盖率为 93.10%。** 该指标统计实际执行的测试，不保证每种参数变化都可检出。其余 23 个位号仅获连接或结构信息。芯片内部及整板全电路未做晶体管级仿真。

| 指标 | [本机首轮及复跑](results.json) |
|---|---:|
| 整板有无改动判定准确率 | 48/58 · 82.76% |
| 至少命中一个真实故障的板 | 43/53 · 81.13% |
| 缺陷检出，要求类型和位置同时正确 | 48/58 · 82.76% |
| 严格自动还原，含漏检和转人工 | 30/53 · 56.60% |
| 原样对照误报及误改 | 0/5 |

板数和故障点数恰好都为 58。5 份双故障各多一个点，另有 5 份无故障对照。评分中任何注入改动都算正例，部分改值仍在测试窗口内。

- **PCB 单侧**共 35 份故障副本。板侧数值漂移、焊盘缺失连接、错误接网、两个焊盘换网、走线缺口以及数值与接网双故障各 5 份，均恢复。另 5 份移除了布局元素，全部报警，因缺少原始放置坐标而拒绝补放。未注入真实板上的物理焊接缺陷。
- **双文件共同偏差**共 18 份。电阻变为 1.6 倍或电容变为 0.3 倍时漏报 9/9。电阻变为 100 倍、电容变为 0.001 倍时检出 8/9。另一个电阻未进入当前测试网络。对这些改值，程序只报告异常，不凭单次响应猜原始料值。
- **严格还原**要求报警集合完全正确、写入新目录、重新解析后异常清零、与原始双文件完整 XML 设计语义一致。比较忽略空白、接点和线段排列、直线端点方向及坐标格式。EAGLE 文件检查未调用厂商编辑器 DRC，局部断线修复仅处理同层同宽的共线短缺口。新副本一律保留 releaseReady=false。

## 非线性合成留出组

[ngspice](https://ngspice.sourceforge.io/download.html) 44.2 在本机 WSL 环境中执行瞬态分析。[仿真接口](simulator.py)由数值和白名单构造网表，使用通用一级 NMOS、二极管方程和脉冲激励。对实际工程提取上下拉负载、供电电容和双向电平转换支路。采用 3.3 V、5 V、测试电容、电荷注入和电压阈值等统一假设，未将厂家专用模型或实物波形作为输入。

[全新开关组](switches.py)包含 60 张合成板、294 条独立支路，覆盖栅极开路、漏装 MOSFET、钳位二极管反接、输出桥连、电阻及电容改值。12 张原样、36 张单故障和 12 张双故障。仿真比较高电平、导通低电平、关断后恢复电压和供电电流。对异常支路试算替换、补件、去桥连和极性校正，若多个位点可解释异常则转人工。选择修复后重新读盘并清除瞬态缓存复测。

整板判对 60/60，检出 48/48 张故障板、60/60 条异常支路。单点修复 31/36，双点 10/12。**位点正确且功能恢复 41/48（85.42%）**，其中原始参数也完全恢复 31/48（64.58%）。7 份含锁定故障支路，未修改。合成修复与真实工程严格还原分开计分。本轮由确定性推理与本机仿真执行，未用大语言模型作判断。

## 嘉立创专业版原生验收

[回归入口](native_spice.py)限定在既有 555 呼吸灯工程的库外新副本，检查无头会话路径、工程身份、单板布局与器件封装。这个已知工程单独验收，不参与跨工程指标。

1. 调用原生 replace 接口将 R8 的 220 kΩ 器件换为 47 kΩ 器件并导入 PCB。R8 是预先指定的定时电阻。根据 3.3 至 4.2 秒理想周期窗口在三个同封装候选中选回 0603WAF2203T5E，恢复计算周期 3.743 秒。复核厂家型号、PCB 数值、位置及焊盘网络。
2. 移除 LED_K 上两段走线，DRC 报两个断连对象。由 DRC 对象、剩余线端、焊盘和障碍物求同层 45 度候选路径。首条路径触发三处覆铜安全间距违规，按新线段 ID 撤销并比对未选对象。第二条路径通过两段新线连通。
3. 保存、关闭、重开后，31 个器件、109 个焊盘、307 条走线、15 个过孔及网表完成复核，原工程文件树哈希未变。[最终 DRC 为零](native.json)，ERC 保留原有 ATTRMATCHCODE、CHECKFLOATPIN、OBJECTOUTSIDESHEET 三条警告，未通过严格放行。此入口限于回归板、同封装替换及单层两端点短距离补线。

## 复现

使用开发分支仓库根目录，确保 ngspice 44.2 在 PATH。示例下载公开源文件并验证 SHA-256。使用新的目录，避免覆盖既有试验。若 ngspice 构建或网表输出精度不同，原始输出摘要可能改变。

~~~bash
mkdir -p tmp
python3 -B 09_agent/spice09/fetch_sources.py tmp/new-trial
python3 -B 09_agent/spice09/trial_spice.py prepare tmp/new-trial
python3 -B 09_agent/spice09/trial_spice.py run tmp/new-trial
python3 -B 09_agent/spice09/trial_spice.py score tmp/new-trial
python3 -B 09_agent/spice09/eagle_spice.py tmp/new-trial/input/e61 --repair-copy tmp/checked
python3 -B -m pytest -q 09_agent/spice09
~~~

原生试验需在 Windows 下配置嘉立创专业版 CLI。将 $sourceProject 指向对应的已关闭 555 工程索引文件。首条命令会在新目录创建并修改副本，第二条只读复验记录。若编辑器版本导致首条路径直接通过，则不会触发重试。

~~~powershell
python -B -X utf8 09_agent/spice09/native_spice.py $sourceProject tmp/native-trial
python -B -X utf8 09_agent/spice09/native_spice.py $sourceProject tmp/native-trial --check-only
~~~

[冻结清单](freeze.json)和汇总结果可公开核验。项目原件、变体、编辑器记录与本机依赖留在本地。
