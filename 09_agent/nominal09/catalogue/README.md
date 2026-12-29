# 实装订货号与标称值

[求解器](fitted.py)只接收当前 EAGLE 原理图和 PCB 的 XML 字节。电阻单位为 Ω，电容为 pF。先核对库、实装选项、封装、焊盘和两个引脚的网络，再根据订货号生成目标，最后读取两侧标称作比较。缺少原始元件、工况冲突、支路已有争议、极性不明或双图不同值时均不提议。电容额定电压还要与可解析的电源轨核对。

- `inspect(pair, only=None)` 逐件返回同一器件的现值 `observed` 和目标 `q`。另给出厂商、订货号、封装、额定电压及证据字段。双端标识只能说明两处记录相同。
- `recover(pair)` 只返回同步偏离的位号及局部提议。重开后用 `verify(pair,ref,q)` 重新提取证据，并同时要求目标、两侧实值和指定值相等。
- PARTNO、PART NUMBER、P/N、PART# 和料号等通用字段必须命中精确登记型号，还需要双侧标识一致、同侧确认厂家或独立选型一致中的至少一条。备选字段只可否决。现有规则支持的其他系列仅在明确厂家料号、同侧厂家和独立选型均匹配时保留。库与实例、原理图和 PCB 都可能来自同一记录。

## 规格来源

[本轮数据](models.json)记录 158 个厂家产品页、211 个完整订货号及各自链接。不同包装尾缀可能具有相同电气规格。16 个型号与[既有 22 个登记型号](../../arbscan09/evidence/README.md)重合，逐条核对的厂商、类别、封装、标称和电容额定电压一致。合并时要求这些字段相等，精确表从 22 增至 **217 个订货号**。库存状态和供货批次不参与推断。

| 厂家 | 本轮产品页 | 订货号 | 校验范围 |
|---|---:|---:|---|
| Panasonic | 133 | 133 | 官网单型号的英制封装、阻值、公差与额定功率，如 [31.6 kΩ](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ3EKF3162V)、[10.2 kΩ](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ3EKF1022V) |
| Samsung | 23 | 76 | 厂家页面明确列出的封装尾缀、容值、公差及额定直流电压，如 [CL10B104KB8NNN 系列](https://product.samsungsem.com/mlcc/CL10B104KB8NNN.do) |
| TDK | 2 | 2 | 逐页人工核对 [CGA5L1X7S1A226M160AC](https://product.tdk.com/en/search/capacitor/ceramic/mlcc/info?part_no=CGA5L1X7S1A226M160AC) 的 1206、22 µF、10 V 以及 [C1608X7R1E334K080AC](https://product.tdk.com/en/search/capacitor/ceramic/mlcc/info?part_no=C1608X7R1E334K080AC) 的 0603、330 nF、25 V |

其余 6 个沿用条目，逐一复核了 5 个 [Panasonic 历史页面](../../independent09/supply/README.md)和 [KEMET C0603C180J5GACTU 规格页](https://search.kemet.com/component-documentation/download/specsheet/C0603C180J5GACTU)。订货号匹配使用大小写规范化及既有的 ERJ、ERA 连字符约定。未对未知后缀作模糊匹配。

## 历史工程开发回放

[逐案记录](history.json)复用上轮已经解封的两份工程，每个已知阻容位置分别注入 0.1 倍和 10 倍同步错值。基线重新运行上轮 `part_evidence.recover`。新版逐份写入全新本地副本并重开，重查标称和证据，再反向改回并逐字节核对原件。两份完好对照均无误写。模型调用为零。

| 工程 | 位号 | 旧版提议正确 | 新版校验后正确写回 | 误写 |
|---|---:|---:|---:|---:|
| GaloisInc | 16 | 32/32 | 32/32 | 0 |
| juchong | 7 | 0/14 | 4/14 | 0 |

新增恢复来自 C3 和 R1 两个位号。其余位置继续受已有支路争议约束。本次为已知样本的局部能力回放，主试验及整板放行另行评估。

**同步过期仍是危险情形。** 封装或焊盘不符、追加冲突字段、厂商错误、禁装等 124 个负控均无提议。另对 6 个完好电阻同时将双图订货号换为同封装的另一有效型号，6/6 仍出现错误提议。这组只生成预览，不写文件。生产使用须另行核实版本、实装记录和独立电气证据。

## 复核

在仓库根目录执行。离线型号复算以文件名为完整 Panasonic 规格型号或去掉包装尾缀的 Samsung 型号。该步骤解析本轮缓存的 156 个产品页，并核对旧档 5 个型号。TDK 与 KEMET 采用上文的逐页核对方式。若使用新目录并增加 `--fetch`，脚本会从对应厂家网址重新获取页面。页面变化、连接失败或规格差异均会中止。

```powershell
$d = "09_agent/nominal09/catalogue"
$w = "artifacts/nominal09/catalogue"
python -B -X utf8 -m pytest -p no:cacheprovider -q $d
python -B -X utf8 "$d/verify_models.py" $w --old-archive artifacts/independent09/supply
python -B -X utf8 "$d/replay_catalogue.py" artifacts/arbscan09/evidence "$w/replay2"
```

回放需要[原实验的固定公开输入](../../arbscan09/evidence/projects.json)和既有 freeze 目录，输出路径须全新。仅在本机保存第三方网页、工程文件和变体。
