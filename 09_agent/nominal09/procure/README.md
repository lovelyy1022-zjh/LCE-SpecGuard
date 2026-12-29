# 真实装配记录、采购料号和版本核验

本专项采用同一新来源的三个真实设计。**只有 Lemming_SMD 具备本次要求的装配清单、PCB 坐标表与采购料号三份配套证据。** 两个 Lagopus 设计仅有对应采购 CSV，用图内独立的器件选型字段作交叉检查，单列计分。三板同属一个仓库，两个 Lagopus 设计同属一个系列。成果是供人工查看的双图局部副本，未授权直接生产或整板放行。

## 证据来源与限制

- [上游仓库固定版本](https://github.com/spectraphilic/wsn_hardware/tree/3fdd8e1c7ca3fd7a4110aa20c58256e624b24fa7)记录了用于传感器站的 EAGLE 设计。[来源清单](sources.json)列出 13 份文件的路径与 SHA-256，均已按提交二次下载核对。仓库、作者、文件、修订、型号及布局签名与历史记录排重，覆盖此前 181 份布局及连线摘要。原件在本次适配过程中用于检查格式和字段，因此按供料开发专项计，不进入冻结主盲测。
- [Lemming_SMD](https://github.com/spectraphilic/wsn_hardware/tree/3fdd8e1c7ca3fd7a4110aa20c58256e624b24fa7/Lemming_SMD)提供对应的[制造商料号 CSV](https://github.com/spectraphilic/wsn_hardware/blob/3fdd8e1c7ca3fd7a4110aa20c58256e624b24fa7/Lemming_SMD/Lemming_SMD.csv)、[原理图 CAM 装配导出](https://github.com/spectraphilic/wsn_hardware/blob/3fdd8e1c7ca3fd7a4110aa20c58256e624b24fa7/Lemming_SMD/CAMOutputs/Assembly/Lemming_SMD.txt)和[PCB 位置清单](https://github.com/spectraphilic/wsn_hardware/blob/3fdd8e1c7ca3fd7a4110aa20c58256e624b24fa7/Lemming_SMD/Lemming_SMD_part)。后两份均为 2020 年 10 月 6 日导出。它们与图纸同源，不能推断实物实际贴装情况。额外使用[另一版装配导出](https://github.com/spectraphilic/wsn_hardware/blob/3fdd8e1c7ca3fd7a4110aa20c58256e624b24fa7/WSN_2/Lemming_SMD_2_2_2019-12-19/CAMOutputs/Assembly/Lemming_SMD_2_2.txt)测试拒写。这份文件带有 2019 年 12 月 19 日的导出时间和不同设计名，不能作为当前装配表。
- [Lagopus A](https://github.com/spectraphilic/wsn_hardware/blob/3fdd8e1c7ca3fd7a4110aa20c58256e624b24fa7/Lagopus_Board/Lagopus_A.csv)和[Lagopus B](https://github.com/spectraphilic/wsn_hardware/blob/3fdd8e1c7ca3fd7a4110aa20c58256e624b24fa7/Lagopus_Board/Lagopus_B.csv)采用同目录的同名双图与订货号，未从图纸另造 BOM。上游没有在仓库根声明整个工程的再分发许可。仅提交代码、来源索引与衍生统计，原始工程、清单、错值副本及回读文件只在本机。
- 候选筛查还接触到 magyarm/beaglebone-fpga，因所列图纸为其他格式未采用。后续新留出应同时排除该仓库和 spectraphilic/wsn_hardware。

## 规格库与约束

[电阻数据库](parts.json)采用 8 个 Panasonic 官网型号页，核实阻值、EIA 封装、功率和容差。实际改值核验使用阻值与封装，功率和容差留待上层电气验算。

[ERJ2RKF1002X](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ2RKF1002X)、[ERJ2RKF4701X](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ2RKF4701X)、[ERJ2RKF1003X](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ2RKF1003X)、[ERJ3EKF1001V](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ3EKF1001V)、[ERJ3EKF1002V](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ3EKF1002V)、[ERJ3EKF1003V](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ3EKF1003V)、[ERJ3EKF2201V](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ3EKF2201V)、[ERJ3EKF4701V](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ3EKF4701V)。


电容按 [Vishay 文档 45199 第 3 页](https://www.vishay.com/docs/45199/vjcommercialseries.pdf#page=3)的 VJ 商用品编码提取 0603 和 pF 标称。仅对这里出现的四种订货号应用该解码。未确认供货、实际场强、耐压裕度或所有选码可订购性。

版本核验使用固定上游提交、清单摘要和电阻电容去标称后的双图结构摘要。订单需有唯一位号和数量，装配表需数量一致。具备装配文件时检查物料、装配值、封装、PCB 坐标、旋转、库名、两个焊盘和网络。没有装配文件时要求订单与图内独立选型同值。采购冲突在单个器件上隔离，不作为板级报警。读取两端当前值只用于判断是否发生同步偏差。原图结构若有额外改动会阻止此专项继续，不能直接把单点能力外推到断路、缺件同存的整板。

## 专项设置

逐板保留一个未注入副本，在其余副本中一次只改一处位号。覆盖三板全部 45 颗可识别的 R/C，每颗分别向上或向下改为原值的 10 倍或 0.1 倍，原理图和 PCB 同步修改。总计 90 个错值、3 个原样副本，两个方向共用同一证据，不能视为独立料号。生成样本时锁定来源、程序、输入与答案摘要。求解流程只读受测副本及外部清单，在决定封存后，评分流程才使用原始值逐项比较。评分器使用独立于修复模块的单位解析，并将新值换回原值后逐字节比对。

每个副本还试验不提供证据、换成另一块真实板的清单、伪造版本号、交换两个不同料号的真实位号。Lemming 另用旧装配表替换当前清单。换位和旧表是在文件摘要核验时拒绝，另设绕过摘要的料号层单元核验，区分文件完整性保护和语义冲突检查。

## 结果

[逐副本结果](result.json)以同步改对两端值且其余字节未动为成功。原样三板均未写入。已写的 50 份副本中无误修，另外 40 份错值副本保持原样。

|设计|采购之外的核对依据|位点数|修复成功|成功率|
|---|---|---:|---:|---:|
|Lemming_SMD|装配清单、PCB 位置表|17|32 / 34|94.12%|
|Lagopus_A|图内选型|22|6 / 44|13.64%|
|Lagopus_B|图内选型|6|12 / 12|100.00%|
|合计|三板分层汇总|45|50 / 90|55.56%|

所有 93 组无证据请求均未写入。错板、伪版本、交换位号分别 93 / 93 次阻断，旧装配表 35 / 35 次阻断。共 314 次拒写，三份错板清单、三份换位表和一份旧表在多次注入中复用。

Lemming 的 C1 订货号 VJ0603Y103KXAAC 解出 10 nF，装配与位置表为 10 µF，两次注入都留待人工核对。Lagopus A 的 R13、R14 订货封装为 0402，实际板上为 0603，其他 17 颗缺乏与订货互证的独立选型。采购 CSV 配图内选型合计修复 18 / 56。三板原本的证据差异足以改变结果，不能把这组差异解释成增加装配表产生的因果增益。

[评分后补充检查](audit.json)直接在料号判定层替换 20 个确认过的电阻，错封装和同封装错阻值各 20 / 20 拒绝。三块板各取一个已通过的副本，在临时 PCB 回读前故意追加一个字节。三次均清除临时副本、原输入无变化，再次提交的输出摘要均与首次一致。

## 离线接口

将 `09_agent/nominal09` 放入 Python 模块搜索路径。传入固定项目根目录下的真实证据文件和隔离副本，输出目录必须不存在，父目录应已创建。

```python
from procure.purchase import read_pair, load_bundle, inspect, repair
pair = read_pair(damaged_copy)
bundle = load_bundle(source_root, "Lemming_SMD")
rows = inspect(pair, bundle)
accepted_refs = repair(pair, bundle, new_review_folder)
```

支持 `Lemming_SMD`、`Lagopus_A` 和 `Lagopus_B` 三个固定设计。加载供料时只读清单，求解器不接触完好图纸。无证据返回空，`proposal` 单位为 Ω 或 pF，`conflict` 表示只给出冲突原因。版本或文件错误抛出 `ValueError`。候选在独立临时目录写入，通过重开和逆向字节验证后才公布目录，并附 `verified.json`。未选对象必须保持不变。待审核目录不会替换原件，失败重试使用新目录。

## 复算

从仓库根目录执行。只有 fetch 使用网络。下列命令将创建新输入目录并封存供料专项请求。全部使用本机计算，API 调用 0 次。

```powershell
$d = "09_agent/nominal09/procure"
$s = "artifacts/bom-replay/sources"
$w = "artifacts/bom-replay/session"
$p = "$d/order_trials_external.py"
python -B -X utf8 $p fetch $s $w
python -B -X utf8 $p history $s $w
python -B -X utf8 $p seal $s $w
python -B -X utf8 $p solve $s $w
python -B -X utf8 $p grade $s $w
python -B -X utf8 "$d/audit_orders.py" $s $w "$w/audit.json"
python -B -X utf8 -m pytest -p no:cacheprovider -q $d
```
