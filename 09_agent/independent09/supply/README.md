# 供料单、贴装记录与厂家标称核验

这是独立的同步错值专项。两家来源、三个 EAGLE 设计均未参加本轮主评测。历史排除了 release09 的两份清单，复查了仓库和作者、文件、名称、平移无关布局、引脚网络。两块 PolySync 板来自同一仓库，统计时不可当作两个独立供应商。专项挑选了有公开 BOM 和完整厂家料号的设计。它检验有供料依据时能恢复多少标称，无法推断常见设计的证据覆盖率。

## 真实来源

- [PolySync OSCC 传感接口](https://github.com/PolySync/oscc/tree/45ce9fccda8b75e58612b70bd45d88bc0621126b/hardware/boards/sensor_interface)与[网关](https://github.com/PolySync/oscc/tree/45ce9fccda8b75e58612b70bd45d88bc0621126b/hardware/boards/gateway)使用上游发布的硬件 BOM、MacroFab 贴装导出表和同目录的 EAGLE 图纸。硬件作者为 PolySync Technologies，许可见 [CC BY-SA 4.0](https://github.com/PolySync/oscc/blob/45ce9fccda8b75e58612b70bd45d88bc0621126b/LICENSE.md#hardware)。两份贴装表的字节摘要完全相同。位号、坐标、标称或装配状态在部分位置不一致，拼接前必须检查。当前资料足以核查设计与装配文件之间的一致性，无法据此确认哪一批实物最终采用了这些物料。
- [InFiDEL 传感器 SMT 版](https://github.com/drspangle/infidel-sensor/tree/7717a6b1fd698c42070c5623b51f9c4f136f5664/electrical/smt)使用上游采购 CSV、带厂家订货链接的 BOM.md 和 EAGLE 双图，许可为 [CC0](https://github.com/drspangle/infidel-sensor/blob/7717a6b1fd698c42070c5623b51f9c4f136f5664/LICENSE)。两个采购文件来自同一项目，作为一致性核对，不重复算作两份独立证据。该项目无配套贴装证明，单列为采购清单核验。
- [固定清单](sources.json)列出版本、原始文件路径和 SHA-256。16 份源文件全部按提交再次联网复取，逐字节核对通过。原图、受损图、采购表和厂家页面保留在本机。未从图纸生成供料数据。

[本地 Panasonic 数据表](panasonic.json)存储 12 个型号的阻值、公差、封装和额定功率，依据厂家官网逐型号提取。以下 10 个型号实际出现在专项里，另 2 个 0603 型号只作为库存。采购行先按数量与位号拆分，核验厂家、完整型号、标称、封装和提供的公差。未从零件编码猜测阻值。

- InFiDEL 的型号含 [ERA2AEB183X](https://industrial.panasonic.com/ww/products/pt/high-precision-chip-resistors/models/ERA2AEB183X)、[ERA2ARB363X](https://industrial.panasonic.com/ww/products/pt/high-precision-chip-resistors/models/ERA2ARB363X)、[ERA2VEB1001X](https://industrial.panasonic.com/ww/products/pt/high-precision-chip-resistors/models/ERA2VEB1001X)、[ERA2VEB4701X](https://industrial.panasonic.com/ww/products/pt/high-precision-chip-resistors/models/ERA2VEB4701X)、[ERJ2RHD9101X](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ2RHD9101X)。
- PolySync 的型号含 [ERJ2BQFR30X](https://industrial.panasonic.com/ww/products/pt/current-sensing-chip-resistors/models/ERJ2BQFR30X)、[ERJ2RKF1001X](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ2RKF1001X)、[ERJ2RKF1002X](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ2RKF1002X)、[ERJ2RKF1200X](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ2RKF1200X)、[ERJ2RKF4702X](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ2RKF4702X)。
- 仅入库 的型号含 [ERJ3EKF1002V](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ3EKF1002V)、[ERJPB3D1001V](https://industrial.panasonic.com/ww/products/pt/high-precision-chip-resistors/models/ERJPB3D1001V)。

## 冻结结果

[85 个输入的逐案结果](result.json)包含 82 份同步错值与 3 份原样。每个位号的两种变体共用一个真实设计位置。分母保留所有证据不齐、配准失败和未提出修复的样本。

| 设计 | 原始正阻值位置 | 同步错值 | 旧版图内解码准确命中 | 新版双图自动写回后正确 | 误写 |
|---|---:|---:|---:|---:|---:|
| PolySync 传感接口 | 14 | 28 | 0 | 20 | 0 |
| PolySync 网关 | 22 | 44 | 0 | 0 | 0 |
| InFiDEL SMT | 5 | 10 | 0 | 10 | 0 |
| 合计 | 41 | 82 | 0 | 30 | 0 |

**按所有同步错值计，自动恢复 30/82，即 36.59%。** 按写入计，30/30 复原且未触碰其他对象，原样误写 0/3。传感接口的阻断项为贴装表标作不装配 4 份、位置不符 2 份、找不到位号 2 份。网关贴装表与设计无法得到多数位号认可的共同平移，44 份全部拒写。采购单单独验证的 10 份没有额外贴装坐标要求，不宜和有坐标约束的样本直接作难度对照。旧版只评估图内解码是否有正确目标。本专项未运行旧版 GPT 或整板审批。

另在全部 85 份输入上分别改版号和改动 BOM 字节，两组各拒写 85/85。全程无模型调用，新增 API 费用为零。

## 防护范围与复算

对子项目的发布提交、BOM 摘要和去除全部电阻标称字段后的双图结构做绑定。该绑定只用于选定已知版次的供料单。跨版本修改、换板、断路或缺件会中止当前专项，不能用它来判断多故障整板修复。求解器不读完好图纸和注入位置。贴装表以 mil 为单位估计共同平移，要求至少三个且超过半数电阻的落点一致，再按位号检查装配状态、角度、封装、值和位置。所有拟改器件要求原理图与 PCB 数值一致且两引脚同网对应。只改双图目标的标称字段，保存后重开复核并验证逆操作。冲突项保留给人工，局部修复不授予整板放行权限。

主流程可以调用 `supply_scan.load_bundle(证据根目录, 板名)`，再向 `inspect(pair, bundle)` 或 `repair(pair, bundle, 新目录)` 传入 `{"sch": bytes, "brd": bytes}`。目前适配清单内三套固定版本。证据目录以对应作者为根，仅需 BOM 和贴装或采购链接文件。未提供 bundle 时不提议。校验异常会抛出错误，部分写入目录不具备有效 `verified.json`，必须隔离。原件保持只读。

以下步骤在仓库根目录执行，每次复算选全新的私有输出目录。只有 fetch 联网，其他阶段离线。目录中的 truth.json 只在最后评分时打开。每个受损输入的 SHA-256 作为盲号，三套设计中所有双图同值、正阻值的电阻均注入 10 倍和 0.1 倍偏差，另各留一份原件。零欧姆跳线不计。对照为上一版图内单侧料号解码器的正确命中，未运行 GPT 整板流程。

```powershell
$d = "09_agent/independent09/supply"
$w = "artifacts/supply-replay"
python -B -X utf8 "$d/supply_trials.py" fetch $w
python -B -X utf8 "$d/supply_trials.py" freeze $w
python -B -X utf8 "$d/supply_trials.py" solve $w
python -B -X utf8 "$d/supply_trials.py" grade $w
python -B -X utf8 "$d/audit_supply.py" $w --report "$w/result.json"
python -B -X utf8 -m pytest -p no:cacheprovider -q $d
```

主求解使用来源提供的原生资料，负控单独替换版本或改动 BOM 字节。负控仅验证证据校验与拒写路径，不计入正确恢复。独立核查脚本重新解析双图，按位号比对原始数值，替换回原格式后逐字节确认其余内容完全一致。

## 后续排重

本轮外部证据检索还检查过 OpenAgricultureFoundation/openag-electrical、WATonomous/interfacing-mono 和 OskaOsinski/path_follower_ws。前者名称筛查与历史记录碰撞，后两者含 PolySync 同源清单，均未纳入测试。下轮应在主测排除集基础上补充这些仓库及 [本专项两个来源](sources.json)。
