# 原生工程副本验收

本轮使用嘉立创 EDA 专业版 Windows 无头 CLI。沿用曾经参加开发的公开工程，重新从校验通过的上游文件建立副本。所有编辑、保存、冷重开、回滚均在本轮新副本中完成。数据仅计开发回放，不加入独立盲测。未调用付费模型。

## 结果

本轮复用 2 个来源仓库的 3 个公开设计，完成 17 个实机会话。电子键盘新组合 3/3 处焊盘故障定位并恢复，一次故意漏写触发选择性回滚。另两块板各做一次已知目标电阻改值，实测 2/2 成功同步并恢复。两类试验分开计数。

### 电子键盘

[固定版本公开工程](https://github.com/zhyu-24/mini-synth-keyboard/blob/cf00eba4d84eee4d6cdacb8d14f5f4690550498b/hardware/lceda/elec_piano.eprj2) 含 44 个器件、161 个焊盘、173 条直线。检查器在原板匹配到 104 个有网名的引脚，修复候选为 0。副本将一处 I²C 数据焊盘改到另一网络，另两处数据和时钟焊盘脱网。对重开的受损副本，检查器仅使用其网表和 PCB 记录，精确定位 3/3，无额外候选。

| 冷重开阶段 | DRC | ERC | 当前副本残留 | 已接受修复 |
|---|---:|---:|---:|---:|
| 注入后 | 10 | 0 | 3 | 0 |
| 先修独立时钟焊盘 | 8 | 0 | 2 | 1 |
| 数据网络两项故意只写一项 | 3 | 0 | 1 | 1 |
| 放弃半成品，重开上一检查点 | 8 | 0 | 2 | 1 |
| 完整数据组重试 | 1 | 0 | 0 | 3 |

第二组的 DRC 已降至 3，但网表逆查仍发现 1 处残留。执行器拒收整组，从首组已确认的快照克隆副本，重新核对 2 处待修，再按整组重试。每次决策后测试主动退出修复子进程，再由新子进程从摘要链恢复。共 3 次受控重启，编辑器与用户进程不参与强制退出。

### 已知目标标称值

两个单页设计分别在原理图与 PCB 同时写入相同错值，保存关闭，再从已保存的副本重开。通过核对后，重新加载该副本恢复原值，再保存并独立重开。每块板 4 个会话。

| 固定版本公开工程 | 器件 / 焊盘 | 原始 → 故障 → 恢复 | 各阶段 DRC / ERC |
|---|---:|---|---:|
| [配电板](https://github.com/cailikelog/my_PCB_works/blob/14f6ed6404f0373f4dbe1f3844ab778ff7b2ccac/Power_Distribution_Board/Buck_Converter_PDB/Buck_Converter_PDB.eprj2) | 22 / 71 | 100 Ω → 1 kΩ → 100 Ω | 2 / 61 |
| [单片机板](https://github.com/cailikelog/my_PCB_works/blob/14f6ed6404f0373f4dbe1f3844ab778ff7b2ccac/MCU_Development_Board/STC89C52_Dev_Board.eprj2) | 40 / 176 | 10 kΩ → 1 kΩ → 10 kΩ | 1 / 195 |

两块板的错值阶段、原板和恢复后的原生检查明细完全一致。这两个例子中，同步错值无法靠两侧相等或 DRC/ERC 判定。自动选值还需要独立的功能约束或元件证据。

写入前要求目标唯一、器件与网表标识一致、两个引脚一一匹配且有网名、PCB 未锁定、原值一致。每次在新副本中调用原理图属性更新和保存屏障，再调用 PCB 属性更新与保存。验收按允许变化的原理图值及属性、两行引脚网表值和 PCB 属性独立投影，比对其余可见状态。目标位号、修改值和恢复值由试验预先给定。此项只验证编辑能力，不计入自主推断、定位或修复率。

## 核对范围

- 键盘复用 [逐组验收器](../../intentpair09/native/pair_verify.py)，从原始状态和注入清单独立重建每个应有的部分修复状态，逐次复核引脚、残留和未选对象。完整恢复需要原生 DRC/ERC 明细与原板一致。检查点、输入副本和上游文件均核对摘要。
- 比较可见的器件、焊盘、走线、过孔、板框、网络、原理图连线和覆铜对象标识。弧线只检查数量，未核对覆铜多边形。多页键盘板读取第一页图形及原生网表，仅在 PCB 写入。克隆后的局部库标识可能变化，库引用使用器件 UUID 等字段核对。重开时仅允许未连接提示的显示位置按 0.1 精度比较，对象几何按既有五位小数规范比较。
- [匿名回执](summary.json) 的检查计数顺序为 DRC、ERC。原板已有检查项，所有结果保留 `release=false`。本轮未验证生产放行、双侧缺件恢复或重新布线。
- 实机必须已有本机 CLI 连接且版本匹配，没有其他活动 CLI 会话。只打开随机命名的隔离副本，核对无头会话、项目路径和项目身份，只关闭自己刚打开的句柄。日志、快照和工程文件保存在本地 `artifacts/release09/native/`，不入库。

## 验收与复跑

在安装仓库依赖的环境中，仓库根目录执行以下 PowerShell。第一条 Python 命令只用合成输入和公开汇总，第二条需要本机保留的上游缓存、原生副本和完整回执。两条都不会调用编辑器。

```powershell
$n = "09_agent/release09/native"
python -B "$n/test_native_release.py"
python -B "$n/native_report.py" v1 --verify
```

重新采集时先按 [上轮说明](../../intentpair09/native/README.md) 准备 `keys`、`supply`、`mcu` 的固定版本缓存。使用未用过的前缀，逐条运行，任一步失败即停止。复算只读取数据，不请求网络。

```powershell
$n = "09_agent/release09/native"
python -B "$n/native_release.py" run v2 keyboard --probe
if ($LASTEXITCODE) { throw "topology trial failed" }
python -B "$n/native_value.py" v2 power
if ($LASTEXITCODE) { throw "nominal trial failed" }
python -B "$n/native_value.py" v2 logic
if ($LASTEXITCODE) { throw "inverse trial failed" }
python -B "$n/native_report.py" v2
```

键盘注入已生成 `written.json` 但尚无 `input.json` 时，可用相同前缀将 `run` 换为 `confirm`。已生成 `input.json` 且没有最终回执时使用 `resume`。标称试验可用相同命令继续未完成的检查点，已验收目录拒绝重复写入。校验失败时应保留现场。
