# 嘉立创 EDA 专业版原生工程盲测

Windows 本机使用嘉立创 EDA 专业版无头 CLI，每次只打开带随机前缀的全新副本。只操作通过身份校验的当前会话，退出时关闭自己的句柄。测试用原始工程、注入清单、原生快照、修复副本和会话记录保留在本机。只向仓库提交脚本、公开来源和脱敏汇总。未调用付费模型。

## 来源和资格

[来源清单](sources.json)固定 4 个新作者的公开原生文件、同一提交的许可和 SHA-256。逐一搜索了此前仓库追踪的原生实验来源，未找到这 4 个仓库。下载 GitHub 固定提交归档后，另行核对固定提交的原始文件。各源工程均保留其原许可和归属。

| 代号 | 原始文件 | 许可与适用范围 | 资格 |
|---|---|---|---|
| fresh1 | [环境监测扩展板](https://github.com/SpeechlessPanda/EnvironmentalMonitoringInstrument/blob/539535a701caf3b37343a43578cde2029922277b/hardware/PCB.eprj2) | [MIT](https://github.com/SpeechlessPanda/EnvironmentalMonitoringInstrument/blob/539535a701caf3b37343a43578cde2029922277b/LICENSE) | 17 器件，89 焊盘 |
| fresh2 | [迷你无人机](https://github.com/chiger-git/ESP32_chatpilot/blob/aa0b746bd4b3936eaeb9bb64db8d495200055ddc/hardware/jlc-esp32-mini-drone/ESP32迷你无人机.eprj2) | [仓库许可](https://github.com/chiger-git/ESP32_chatpilot/blob/aa0b746bd4b3936eaeb9bb64db8d495200055ddc/LICENSE) | 首次读取未通过单工程结构校验，未注入 |
| fresh3 | [USB 切换板](https://github.com/MakeACS/HW-USB-Hub-Switch/blob/369dbfa770834211ec9680a57f7b0a0e8152bc86/Hardware/Source/MakeACS%20USB%20Hub%20Switch.eprj2) | [CERN OHL-S 2](https://github.com/MakeACS/HW-USB-Hub-Switch/blob/369dbfa770834211ec9680a57f7b0a0e8152bc86/LICENSE.txt) | 116 器件，434 焊盘 |
| fresh4 | [卡带读取器](https://github.com/GOROman/nes-rom-reader/blob/1cc9dcb2ae9b9cb26d0e833594ff0ba654db1f75/hardware/nes-rom-reader.eprj2) | [NULL License](https://github.com/GOROman/nes-rom-reader/blob/1cc9dcb2ae9b9cb26d0e833594ff0ba654db1f75/LICENSE)，限本轮非商业研究 | 19 器件，240 焊盘 |

## 未知位置的焊盘组合故障

原版 CLI 初筛只读，每工程一个资格会话。通过资格检查且支持注入的 3 个工程全部进入试验。注入前锁定 3 个工程、抽样器、扫描与写回程序、继承的分组与验收模块及首板漏写试验。位号和网络按源文件摘要决定，在同一条信号网上选择两个不同器件，给一处焊盘换网、另一处脱网。第三个器件在独立网络脱网。仅改 PCB 焊盘网络属性，未切断铜线或改写原理图。

每次保存并关闭，再将受损文件复制到新目录打开。扫描子进程从标准输入接收受损双图状态，只用网表、封装焊盘与器件身份求解。执行器在写入前封存提议，将通过授权的完整组合作为一个事务写入副本，关闭后冷重开。首次试验故意少写最后一项，记录拒绝及残留，再从未动过的受损检查点恢复并重试整组。该回滚恢复整个事务。未使用预先指定修复位号或修复网络。

[离线复核](native_receipt.py)在最终决定后按原件和注入清单重新投影每次写入的预期状态，对照全部改动、未选对象和残留。最终要求双图、网表、DRC/ERC 明细与原始对照一致。与上轮相同，弧线只按数量核对，覆铜检查对象标识，未做多边形连通性或重新铺铜验算。多页设计读取第一张图及网表。原板已有的检查项仍然保留，所有试验设定为禁止生产放行。

[三板记录](summary.json)包含 9 个注入点。3 个对照均未产生提议，3 个受损副本均提出了准确的 3 项修复，无额外修改提议。修复器当场接受 2/3，逐次快照严格一致 1/3。独立核实最终落盘状态为 3/3，与首次决定分开记分。全部 19 个无头会话均已退出，其中 4 个为资格检查，10 个为焊盘试验，3 个为 BOM 专项，2 个为事后只读复核。

| 工程 | 原始 DRC/ERC | 注入后 | 最终冷读 | 首次决定及独立复核 |
|---|---|---|---|---|
| fresh1 | 0/19 | 8/19 | 0/19 | 首次只写两项时仍有一处残留，DRC/ERC 为 3/19。拒收后整组回退并重试，修复器通过 |
| fresh3 | 2/1 | 11/1 | 2/1 | 修复器通过，逐次快照严格一致 |
| fresh4 | 1/55 | 12/55 | 1/55 | 同一会话内属性漂移，拒收。另取已保存的试验文件冷读后与原板等价 |

fresh1 注入瞬时的 H5 描述字段出现 Unicode 替换字符，导致严格逐次核对失败。两次独立打开的受损副本均逐项符合从原板重建的目标状态，且修后冷读对照的 H5、引脚、焊盘、线路及检查结果没有差异。保留该例的扫描与修复器判决，并单列这一差异。

fresh4 在同一会话先读取受损图，再读取写入前状态时，既有检查器报告器件属性不一致，在提交快照前终止。原始注入阶段也观测到 U8 的 uniqueId 从空值变为 UNIQUEU8。此次中断发生在写入器输出正式回执之前，未持久化两次读数的全部差异，无法把中断唯一归到 U8。已保留绑定提议、进入写入器前的输入和单份输出副本。独立只读复核使用这份文件的另一份复制件，不重试改值，不变更原有判决。

## 真实装配 BOM 同步错值专项

从 fresh4 的[同一提交装配清单](https://github.com/GOROman/nes-rom-reader/blob/1cc9dcb2ae9b9cb26d0e833594ff0ba654db1f75/hardware/nes-rom-reader-BOM.csv)取得原始 UTF-16 制表符文件，校验 SHA-256。制造商、制造商料号、供应商库存编码、位号、数量和封装由清单提供。该文件为作者随设计发布的选型记录，未取得采购批次和实物装配证明。此工程经过有清单且能绑定位号的筛选，专项成绩不并入三板试验或主组盲测。

在独立副本的原理图和 PCB 上同时改错一只电阻与一只电容。先关闭并冷重开，再给[独立 BOM 求解子进程](native_bom_scan.py)受损双图和带原始摘要的供料表。子进程不接收故障位置、改值清单、原始标称或原件，恢复标称来自清单。同板全部 19 个位号须对应，11 个阻容逐件交叉核对原理图元件名、符号名、订货号、双图封装、器件身份、两端网络及当前标称，任何冲突均中止。原文件中元件名与符号名均含厂家料号，两者可能同源。比较使用精确文本匹配，未测试单位等价写法、版本错配和料号替代。

[专项记录](bom_summary.json)显示，R1 的 10 kΩ 被改为 20 kΩ，C9 的 10 µF 被改为 100 nF。两项均由 BOM 检出并写回正确标称。首次验收对照受损快照和同会话写入前快照时，检查到 U8 的 uniqueId 从空变为 UNIQUEU8，拒收整案，首次通过 0/1。另取已写回文件副本独立冷读，原理图、PCB、网表值与两处原值均对应，未选对象稳定。DRC/ERC 在原图、错误副本和恢复后均为 1/55。仅核对 DRC/ERC 会遗漏这次双图同步错值。

## 离线检查

在仓库根目录执行。第一条只用合成数据和已发布回执。后两条需要本机保留的副本及原始记录，均不创建编辑器会话。

```powershell
$n = "09_agent/independent09/native"
python -B -X utf8 "$n/test_native_blind.py"
python -B -X utf8 "$n/native_audit.py" --verify
python -B -X utf8 "$n/native_bom_audit.py" --verify
```

## 用独立工作目录复现

每轮使用新的仓库检出及全新的 `artifacts/independent09/native/`。确保专业版已打开，CLI 版本匹配且无其他活动 CLI 会话。每步单独执行，遇到异议保留原始记录，先验证会话关闭，勿自动重试写入。抓取通过 HTTPS 访问固定版本公开文件，后续采集只操作生成的测试副本。

```powershell
$n = "09_agent/independent09/native"
function Invoke-PcbNativeTrial([string]$File,[string[]]$Options) {
    python -B -X utf8 "$n/$File.py" @Options
    if ($LASTEXITCODE) { throw "Native trial stopped" }
}
foreach ($key in "fresh1","fresh3","fresh4") {
    Invoke-PcbNativeTrial native_batch @("fetch",$key)
    Invoke-PcbNativeTrial native_batch @("qualify",$key)
}
Invoke-PcbNativeTrial native_receipt @("freeze")
Invoke-PcbNativeTrial native_batch @("run","fresh1","--probe")
Invoke-PcbNativeTrial native_batch @("run","fresh3")
Invoke-PcbNativeTrial native_batch @("run","fresh4")
Invoke-PcbNativeTrial native_bom_trial @("fetch")
Invoke-PcbNativeTrial native_bom_trial @("run")
```

第三个焊盘试验被拒后，BOM 专项从只读上游创建另一份副本，可独立执行。仅在 fresh4 写入后缺少正式回执且 BOM 也已写入却被拒的情况下使用 `python -B -X utf8 "$n/native_failed_cold.py"`，从两份未放行的文件生成新的只读复核副本。该工具不修改拒收判决。

[原始严格核对](native_receipt.py)要求所有中间状态相符且无中断。该条件在本轮没有全部满足。[独立复核](native_audit.py)和 [BOM 复核](native_bom_audit.py)专门核对本轮的异常路径。复现会生成不同的副本摘要，命令行 `--verify` 只用于复核本次保留记录。
