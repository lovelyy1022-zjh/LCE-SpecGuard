# 原生 EDA 多故障逐项验收

本轮在 Windows 本机嘉立创 EDA 专业版无头 CLI 中进行。公开工程经适配，单列为开发回放，未使用模型、外部评测集或付费服务。全部改动发生在随机命名的新副本上，原件只读。正式发布开关始终关闭。

## 实测范围

5 个候选工程中，3 个完成双故障注入和重开，来自 2 个上游仓库。**首轮定位 6/6 处，恢复 2/3 板**。两个跨文档案例按位号、焊盘、原网络和当前网络同时核对。走线案例按层、网络、宽度及精确断口核对。

| 工程 | 受检内容 | 原板 → 注入重开 → 首轮修复 | 首轮结果 |
| --- | --- | --- | --- |
| f10_1 降压配电板 | 22 个器件，71 个焊盘。一个焊盘脱网，另一个错接到该网络 | DRC 2 → 9 → 6 → 2，ERC 固定 61 | 两次逐项保存、退出和续修，恢复原始状态 |
| f10_0 单片机开发板 | 40 个器件，176 个焊盘。不同器件各有一个焊盘脱网 | DRC 1 → 10，ERC 固定 195 | 找到两处脱网，因另有 3 处网络异议停止写入 |
| f13_0 遥控板 | 3 个器件，33 段走线。底层两个网络各删除一段铜线 | DRC 2 → 6 → 2 | 恢复断口，整板铜线覆盖及原分段一致，仅验证 PCB |

三个原板均没有生成自动修复动作。单片机板在注入前已存在三条原理图与 PCB 网络分歧，需要独立复核。恢复以回到原始工程可见电气状态为准，保留当时的 ERC、DRC 问题。

### 事后回放与负对照

首轮停止后，开发了异议隔离模式。只允许隔离同一未选器件、同一原理图网络与 PCB 网络之间重复出现的已连接焊盘分歧。候选器件或它的原网络、目标网络只要与异议重叠，立即停止。隔离不会把有分歧的接法认定为正确。

在单片机板另一新副本上，两条脱网支路与三条原有分歧没有交集。两次退出并重启后，故障数从 2 降到 1 再降到 0，DRC 从 10 降到 2 再降到 1，ERC 始终 195。独立验收逐阶段核对原理图反向网表、焊盘、三条异议及其他未选对象，确认全部保持原样。**本次事后回放单列 1/1**，首轮成绩保持 2/3。

配电板负对照先修正错误接网，在仍有一个脱网焊盘、DRC 尚为 6 时尝试结束。系统拒绝验收，回滚后重开比对，确认恢复到受损输入的两处故障状态。该负对照通过 1/1。

累计核对 [上一轮双文档回放](../../limits09/native/summary.json) 的 7 个设计和 [更早的 PCB 独立样板](../../reblind09/native/summary.json) 的 2 个设计，共 12 个不同工程。新项目按独立工程文件与摘要统计，器件、焊盘、走线数量三元组也与历史组逐一比对。一个工程的多个文档、多个副本和重复回放均只计一次。历史只合计工程数，修复率按本批三块计算。

## 验收逻辑

1. `loop_inject.py` 校验来源与许可摘要，打开新副本。只对唯一跨文档 ID、位号和连接证据一致的未锁定焊盘注入。原始和受损快照仅供独立验收。原生存盘后，另建副本冷启动重开。
2. `loop_run.py` 和 `loop_gate.py` 只读受损工程与可见快照。网表针脚和 PCB 两种焊盘读数一致、同器件有其他正确针脚、目标网络有铜线或焊盘支持时，先纠正错接，再恢复断开。每次只动一个焊盘。写后核对完整可见差分，用原理图反向网络索引复查目标。每步关闭编辑器，把文件摘要、状态摘要和上一步引用落盘，主动终止子进程。新进程校验检查点，重新读取剩余故障。
3. `loop_verify.py` 独立读取注入前快照与干预记录，每一步均从原板构造“只剩未修故障”的期望状态。核对器件、焊盘、线段、过孔、板框、网络、原理图连接、覆铜标识和原生检查。配电板存盘前后，一处未连接提示的显示坐标从一位小数变为三位，故只对同一对象未连接提示的位置按 0.1 mil 比较。铜线和焊盘沿用严格几何核对，最终 DRC 以原始明细为准。没有比较弧线完整形状和实际填充多边形。
4. `loop_trace.py` 仅用于单 PCB 且没有可靠跨域配对的工程。原生 API 切断两条走线，保存和重开。复用独立铜线诊断器，按同层同宽同网的相向端点补线、重铺、保存并再次重开。该路径不使用网表逐项重启机制。
5. 负对照和异议隔离各用独立的检查点链和新副本。回滚从冻结的受损输入重新建立副本，核对故障清单和未选对象。两者都不改变首轮分母。

## 来源与未完成注入的候选

[清单](sources.json) 固定上游提交、原生文件和许可文件的 SHA-256。代码仓库不包含第三方工程、器件库、原生标识、会话日志或快照。

- f10_1 [Buck Converter PDB](https://github.com/cailikelog/my_PCB_works/blob/14f6ed6404f0373f4dbe1f3844ab778ff7b2ccac/Power_Distribution_Board/Buck_Converter_PDB/Buck_Converter_PDB.eprj2)、f10_0 [STC89C52 开发板](https://github.com/cailikelog/my_PCB_works/blob/14f6ed6404f0373f4dbe1f3844ab778ff7b2ccac/MCU_Development_Board/STC89C52_Dev_Board.eprj2)、f10_3 [机械臂末端板](https://github.com/cailikelog/my_PCB_works/blob/14f6ed6404f0373f4dbe1f3844ab778ff7b2ccac/Power_Distribution_Board/Robot_Arm_End_PDB/Robot_Arm_End_PDB.eprj2) 共用上游 [MIT 许可](https://github.com/cailikelog/my_PCB_works/blob/14f6ed6404f0373f4dbe1f3844ab778ff7b2ccac/LICENSE)。f10_3 首次注入调用超过 240 秒，未取得受损回执，该副本弃用。后续注入按 120 秒限制单次调用。
- f13_0 [Remote AC Controller](https://github.com/nobodycareme/remote-ac-controller/blob/bd036132e6f9bd2028b3a1a977b31fb000af0394/hardware/pcb/source/Remote_AC_Controller_PCB_Rev1.0.1.eprj2) 采用上游 [Apache-2.0 许可](https://github.com/nobodycareme/remote-ac-controller/blob/bd036132e6f9bd2028b3a1a977b31fb000af0394/LICENSE)。原理图与 PCB 位号和标识无法配对，转为纯 PCB 走线验证。上轮只做过适配尝试，本轮首次完成注入、保存和恢复。
- f8_0 [FacileFOC](https://github.com/lingetech/FacileFOC/blob/01d9832398dd1ec565e4f04ced7aa312d5f094aa/硬件/无刷电机控制器v2.8/无刷电机控制器v2.8.eprj2) 采用上游 [GPL-3.0 许可](https://github.com/lingetech/FacileFOC/blob/01d9832398dd1ec565e4f04ced7aa312d5f094aa/LICENSE)。原生枚举到两份原理图和两份 PCB。当前第一对文档没有找到可确认的同一器件，未写入。该结果不能推断其他文档也无对应关系。

## 复核命令

从仓库根目录启动，使用 Python 3.12 和项目依赖。离线测试不启动编辑器，可以复算[匿名汇总](summary.json)。完整复核需要本机证据目录 `artifacts/loop-native/`。

```powershell
$n = "09_agent/loop09/native"
python -B -m pytest -p no:cacheprovider -q $n
python -B "$n/loop_verify.py" j1_f10_1 j1_f10_0 t1_f13_0 --probe j1_f10_1 --isolate j1_f10_0 --verify-summary
```

重新生成需空闲的专业版 CLI。使用全新名称，首次运行可用下列 j2、t2。工具会拒绝已有会话，只关闭它自己启动且文件名通过校验的会话。已下载并验证摘要时省略下载步骤。显式 `--fetch` 仅请求清单中的公开工程和许可。

```powershell
foreach ($id in "f10_1","f10_0","f13_0") {
    python -B "$n/loop_inject.py" cache $id --fetch
}
python -B "$n/loop_inject.py" j2 f10_1
python -B "$n/loop_inject.py" j2 f10_0 --mode open
python -B "$n/loop_inject.py" j2 f13_0 --mode triple
python -B "$n/loop_run.py" j2_f10_1
python -B "$n/loop_run.py" j2_f10_0
python -B "$n/loop_trace.py" t2_f13_0 j2_f13_0 f13_0
python -B "$n/loop_run.py" j2_f10_1 --probe
python -B "$n/loop_run.py" j2_f10_0 --isolate
python -B "$n/loop_verify.py" j2_f10_1 j2_f10_0 t2_f13_0 --probe j2_f10_1 --isolate j2_f10_0
```
