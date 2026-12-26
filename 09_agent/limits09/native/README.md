# 嘉立创 EDA 原生工程断点续修

本目录记录 Windows 本机专业版 CLI 开发回放。每个验证对象来自安装包内置样板或固定版本的公开原生工程。两条三故障用例共用同一块板，按两次注入、一个工程计算。外部项目经过适配，全部排除在独立盲测之外。整个流程没有调用大模型。

## 原生操作与验收

- 所有改写都在新生成的 `SpecGuard-Copy` 副本上执行。输入、保存后读回、新副本重开各有快照。沿用上一轮的独占会话检查，编辑器已有其他会话时拒绝启动。
- 单页样板覆盖双端缺件、原理图和 PCB 同步错值、PCB 焊盘脱网。只解析一个标称和明确的精度、电压或功率注释。料号解码或相同料号的其他器件必须支持目录和描述给出的目标值。两个不同标称、证据矛盾、目标重叠和多候选均拒绝自动写入。
- 多页工程采用单独的焊盘模式。读取第一页图形和原生网表，核对 R/C 器件的位号、跨文档 ID、焊盘及另一引脚的网络。只写 PCB 上的空网络，不尝试修复未读取的图页。该模式不检验双端缺件和同步错值。
- 写入后关闭编辑器、记录文件与快照摘要，故意退出 Python 子进程。新进程从检查点核对输入、逐步重开。支持重建时另行核查焊盘注册、覆铜与电气等价。缺件证据不足时默认停止。仅在 `--probe` 负对照里试修可判定的两处，再验证残留和回滚。
- `limit_run.py` 只接收受损输入与可见快照。离线的 `limit_verify.py` 单独读原件快照，核对注入、未选对象、网表、走线、覆铜标识和 ERC/DRC。焊盘模式必须恢复原来全部可见状态及违例记录。原板已有问题保留原计数。全部候选禁止直接发布。
- `postHocDangling` 是复盘新增统计，计算同时满足 ERC 导线悬空、PCB 有走线且只剩一个焊盘的网络数。它不参与已完成的动作与评分。ValveTester 在注入前后由 0 变为 4，提示需要人工检查，无法据此确定连接器型号。

## 本轮样本

8 组有 5 组通过独立验收，6 组完成断点重启，其中 1 组发现残留并回滚，另 2 组未进入修复。两组三故障中，第一组完成原生元件重建、重新覆铜和整板对照，第二组回滚。包含双端缺件的 4 组仅恢复 1 组。

6 个公开项目进入编辑器，5 个完成注入并重开。加上两块内置样板，合计 7 个不同设计、8 组故障、12 个故障位置。原板按设计去重后有 0/7 触发对应模式告警。4 个项目仅检查空焊盘，正常板分母不能用于估计全功能误报率。

| 场景 | 组数 | 精确定位 | 判定条件 |
| --- | ---: | ---: | --- |
| 焊盘脱网 | 4 | 4/4 | 位号、引脚、恢复网络全部一致 |
| 双端连接器缺件 | 2 | 0/2 | 要求唯一位号，阵列告警单独记录 |
| 双端缺件、错值、脱网 | 2 | 5/6 | 缺件位号、错值位号与新旧值、焊盘网络逐故障核对 |

三故障均来自同一内置设计。旧版同组精确定位 3/6。新增解析找回了带精度注释的电阻错值与带耐压注释的电容错值，第二组仍未定出缺件位号。8 组共精确定位 9/12 处，全部定位正确的有 5 组。

第二组三故障中，缺失电阻在剩余电路的同类同封装数量和同模板数量都为 0。负对照强制先修两个证据充分的故障。重开后 DRC/ERC 从受损的 6/1 变为 2/1，缺件警报仍在，已从受损输入回滚并核对未选对象。第一组缺失电容另有 2 个同模板器件，单独列报。

首次跨文档写入曾在 240 秒调用预算内超时。超时副本没有已确认的检查点，因此不能直接续用。现行脚本在跨文档写入前先加载双文档，并从上一个已确认输入另建副本。若某一阶段超时，待本会话关闭后用同一作业名重跑 `limit_run.py`。最终状态缺失时，默认核验失败，显式添加 `--include-incomplete` 可保留故障注入统计并将这些组计为未完成。

f11_0 在切断焊盘后，4 个只存在于 PCB 的未选器件出现了临时 ID，重开后消失。离线工具单列这些差异，要求重开的未选对象与注入前严格一致。写入门控不忽略未选对象标识变化。

### 新增公开工程结果

可注入项目通过 4/5，若计入无法安全注入的工程则为 4/6。四个成功案例均仅改动一个 PCB 焊盘，均完成中断、冷启动、重新打开和独立核验。下表为原生 DRC/ERC 条数。

| 工程 | 图页 | PCB 器件 | 原始 | 受损 | 修复后 |
| --- | ---: | ---: | ---: | ---: | ---: |
| f5_1 | 3 | 44 | 1/0 | 2/0 | 1/0 |
| f6_0 | 2 | 57 | 16/152 | 18/152 | 16/152 |
| f11_0 | 1 | 28 | 1/1 | 3/1 | 1/1 |
| f0_0 | 5 | 81 | 0/15 | 3/15 | 0/15 |
| f3_0 | 1 | 2 | 0/0 | 0/5 | 未恢复 |

f3_0 连接器缺失没有被原有扫描器发现。内置排线板虽然出现阵列告警，也没有唯一的缺件位号。这两组均未写入修复。

## 输入与许可

公开项目只记录固定提交、工程路径、许可路径及 SHA-256。工程文件、快照、CLI 日志和设备标识留在本地的 `artifacts/limits-native`，禁止随代码提交。下载入口需要显式指定 `--fetch`，仅请求清单内的原生文件和许可说明。

| 标识 | 固定工程版本 | 上游许可说明 |
| --- | --- | --- |
| f5_1 | [mini-synth-keyboard](https://github.com/zhyu-24/mini-synth-keyboard/blob/cf00eba4d84eee4d6cdacb8d14f5f4690550498b/hardware/lceda/elec_piano.eprj2) | [CERN-OHL-P-2.0](https://github.com/zhyu-24/mini-synth-keyboard/blob/cf00eba4d84eee4d6cdacb8d14f5f4690550498b/LICENSES/README.zh-CN.md) |
| f13_0 | [remote-ac-controller](https://github.com/nobodycareme/remote-ac-controller/blob/bd036132e6f9bd2028b3a1a977b31fb000af0394/hardware/pcb/source/Remote_AC_Controller_PCB_Rev1.0.1.eprj2) | [Apache-2.0](https://github.com/nobodycareme/remote-ac-controller/blob/bd036132e6f9bd2028b3a1a977b31fb000af0394/LICENSE) |
| f6_0 | [open-pill-reminder](https://github.com/solitary-dev-50/open-pill-reminder/blob/0dfecd9a9f4eb6639fb0bd2c07f52d3c1ea199de/DOC/PCB/%E5%B0%8F%E8%8D%AF%E8%AE%B0.eprj2) | [CERN-OHL-S-2.0](https://github.com/solitary-dev-50/open-pill-reminder/blob/0dfecd9a9f4eb6639fb0bd2c07f52d3c1ea199de/LICENSE-HARDWARE.en.md) |
| f3_0 | [ValveTester](https://github.com/perspective-amplification/ValveTester/blob/384d8b1a52738f1670c554baa20434bd872b880c/hardware/AdapterBoard.eprj2) | [CERN-OHL-S-2.0](https://github.com/perspective-amplification/ValveTester/blob/384d8b1a52738f1670c554baa20434bd872b880c/LICENSE) |
| f0_0 | [vckb](https://github.com/WellsWang/vckb/blob/cd15261032f8ba439b5bf2a094e53b70b2da5084/src/PCB/LCEDA_Project/VibeKeyboard.eprj2) | [GPL-3.0](https://github.com/WellsWang/vckb/blob/cd15261032f8ba439b5bf2a094e53b70b2da5084/LICENSE) |
| f10_3 | [my_PCB_works](https://github.com/cailikelog/my_PCB_works/blob/14f6ed6404f0373f4dbe1f3844ab778ff7b2ccac/Power_Distribution_Board/Robot_Arm_End_PDB/Robot_Arm_End_PDB.eprj2) | [MIT](https://github.com/cailikelog/my_PCB_works/blob/14f6ed6404f0373f4dbe1f3844ab778ff7b2ccac/LICENSE) |
| f11_0 | [stc-playground](https://github.com/m039/stc-playground/blob/02bba1a6c1d4cf499fcb8d1cd78dddbad54ab089/PCB/STC8G1K017A_Devboard/STC8G1K017A_Devboard.eprj2) | [GPL-3.0](https://github.com/m039/stc-playground/blob/02bba1a6c1d4cf499fcb8d1cd78dddbad54ab089/LICENSE) |

其中 f10_3 为下载校验候选，未运行编辑器。f13_0 打开后没有满足双文档和封装匹配条件的可移除器件，未注入。f5_1 和 f6_0 首轮单页检查拒绝，后续在新副本上按多页焊盘模式重新验证。

## 复跑

从仓库根目录启动，使用项目要求的 Python 环境和本机嘉立创 EDA CLI。确认没有其他编辑器会话。首次复跑用全新的前缀代替下方的 m1 和 m2。工程副本和检查点均不覆盖。

```powershell
$n = "09_agent/limits09/native"
python -B -m pytest -p no:cacheprovider -q $n
python -B "$n/limit_public.py" cache f3_0 f5_1 f6_0 f0_0 f11_0 --fetch
python -B "$n/limit_fixture.py" m1 precision rating ribbon
python -B "$n/limit_public.py" m1 f3_0
foreach ($id in "f6_0","f5_1","f0_0","f11_0") {
    python -B "$n/limit_pin.py" m2 $id
}
python -B "$n/limit_run.py" m1_ribbon m1_f3_0 m1_precision
python -B "$n/limit_run.py" m1_rating --probe
python -B "$n/limit_run.py" m2_f5_1 m2_f6_0 m2_f11_0 m2_f0_0 --pin
python -B "$n/limit_verify.py" m1_precision m1_rating m1_ribbon m1_f3_0 m2_f5_1 m2_f6_0 m2_f11_0 m2_f0_0 --verify-summary
```

最后一条仅复核本地实测证据。删除 `--verify-summary` 可打印新结果。没有本地副本时可用离线单测检查解析、跨域证据、门控与公开汇总。
