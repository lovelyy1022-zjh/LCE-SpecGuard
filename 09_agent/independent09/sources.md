# independent09 独立工程来源

本次主组使用 12 个所有者不同的公开 EAGLE 双图项目。各自有一个固定提交，按提交重新取得 ZIP，核对归档提交、原理图、PCB、说明与许可文件。[封存清单](sources.json)含 URL、SHA-256、布局及接线签名。仓库级许可包括 7 项 MIT、4 项 GPL-3.0 和 1 项 CC BY-SA 3.0，具体适用范围见原项目。未单独确认嵌入库的再分发条件，板文件与注入副本只保存在本机。

## 来源排重

- 递归合并 [release09 主清单](../release09/sources.json)和[额外筛查](../release09/positive_sources.json)。先排除 5,467 个仓库、2,924 名所有者、4,285 个版本和 10,272 个设计文件摘要。仓库、主名、别名、型号和系列交叉核查。与 152 块旧板比对相对坐标及封装签名、忽略网络名和位号的焊盘连线签名。任一相同即跳过，组内同样排重。重新绘制、整体旋转或改线的衍生设计仍可能漏过。
- 从 GitHub 公开 EAGLE 代码检索和历史尚未取过归档的列表项中，实际请求 312 个新仓库。137 个未取得有效归档，8 个无适合同主名双图，138 个因结构、许可或排重条件等未采用。另留出 3 个含装配资料的仓库供独立 BOM 专项使用，2 个排除在范围外。余下 24 个纳入排序。核对 GitHub 仓库元数据，主组均公开、未标记为 fork。所有尝试均已登记，含失败者在内累计 5,779 个仓库、3,236 名所有者、4,460 个版本和 11,567 个设计文件摘要。下轮选板应另行合并独立专项中新增的来源。
- 入选工程须具有可解析的原理图和 PCB，最多 76 个连接位号，4 至 40 个 R/C 位号，至少 4 个符合注入条件。优先有严格无模板、可解码订货号或非重复器件的位置。只使用原件的结构和供应字段排序，核验每板 20 份主测与 4 份独立复检输入均不同。未使用修复结果或模型意见筛选工程。
- [固定排序](fresh_independent.py)依次比较严格无模板、可注入的订货号解码命中、非重复位置、全部解码命中、strictPeer、具有厂家料号的可注入位置、noClass、无模板通孔、通孔和具有厂家料号的全部位号。每列最多计 4 个，降序排列。同仓库同分按文件主名升序，跨仓库同分按 `independent09-v1/` 与仓库全名拼接后的 SHA-256 升序。按序排重并取 12 项。

## 结构覆盖

总计 85 个可注入 R/C 位置。其中非重复位置 36 个，通孔位置 21 个，严格无模板位置 3 个，分属 3 块板。6 块板具有 24 个带厂家料号的器件，符合注入条件且有可解码料号的位置为零。主组不向求解器提供外部 BOM。额外 BOM 结果独立报告。

| 编号 | 固定版本 | 许可 | 可注入位置 | 非重复 | 严格无模板 | 通孔 |
|---|---|---|---:|---:|---:|---:|
| p01 | [benkrasnow/Temperature_sensing_stirbar](https://github.com/benkrasnow/Temperature_sensing_stirbar/tree/4181c29e47616e65a16e385513fa036e6d9f0443) | MIT | 6 | 4 | 1 | 0 |
| p02 | [aubreyrjones/arduino_ethanol_sensor](https://github.com/aubreyrjones/arduino_ethanol_sensor/tree/1ce09f4909f09d2058c4c217db106dbbb6e40db6) | GPL-3.0 | 5 | 3 | 1 | 0 |
| p03 | [pilotak/mqtt-weather-display](https://github.com/pilotak/mqtt-weather-display/tree/df0fe8572cea7c17ca3cbe815b10dc7068736fba) | MIT | 8 | 3 | 1 | 0 |
| p04 | [Neuromancer2701/BLDC_ros_controller](https://github.com/Neuromancer2701/BLDC_ros_controller/tree/6a304ed2a55f25ab909a86150e9df90a89d9ec61) | MIT | 7 | 5 | 0 | 0 |
| p05 | [Xevel/usb2lds](https://github.com/Xevel/usb2lds/tree/fccf4583f51790b2fa60ac61b00075da9ad4072b) | MIT | 4 | 4 | 0 | 0 |
| p06 | [TG-Techie/TG-Watch02-PCB](https://github.com/TG-Techie/TG-Watch02-PCB/tree/02af0c5007f0dff66b9ad339b9b8fe1e6a7b9bb0) | CC-BY-SA-3.0 | 4 | 4 | 0 | 0 |
| p07 | [lpodkalicki/tiny-metal-detector](https://github.com/lpodkalicki/tiny-metal-detector/tree/e3bdb963d39d2c6e747ee096105c9763734bbbf7) | MIT | 7 | 3 | 0 | 0 |
| p08 | [kolosy/ArduSailor](https://github.com/kolosy/ArduSailor/tree/5ae726c61de40bd3fa711a7b7d25c4f0c971d43e) | MIT | 21 | 3 | 0 | 2 |
| p09 | [Quwy/PS2-Serial-Mouse](https://github.com/Quwy/PS2-Serial-Mouse/tree/7923a3ec9e3599b6bc6656f87b26ebf3e55f33f1) | GPL-3.0 | 6 | 2 | 0 | 6 |
| p10 | [mcharlesmorrison/ir-beacon](https://github.com/mcharlesmorrison/ir-beacon/tree/14e2858737033b54a6d2911e2eddbff870931464) | MIT | 5 | 2 | 0 | 5 |
| p11 | [austinscreations/Button-panel](https://github.com/austinscreations/Button-panel/tree/cb257b0828a9d36c7ec6d00c49aec767f3a58e88) | GPL-3.0 | 4 | 2 | 0 | 0 |
| p12 | [caedm/wall-ink](https://github.com/caedm/wall-ink/tree/c2f68c398edb6e47259e4d05e24adc410b13a7c8) | GPL-3.0 | 8 | 1 | 0 | 8 |

主组 48 个单独缺件位置中，3 个严格无模板、14 个通孔。与三故障共用的位置不重复计数。按本地固定清单核对原件或重新取回时，可运行以下命令。第二行会访问公开源，使用不同的输出目录。

```powershell
python -B -X utf8 09_agent/independent09/fresh_independent.py artifacts/independent09/sources
python -B -X utf8 09_agent/independent09/fresh_independent.py artifacts/reproduce-independent/sources --fetch
```
