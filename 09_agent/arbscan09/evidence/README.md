# 从双图料号复核同步错值

接口 `part_evidence.recover(pair)` 使用当前 EAGLE XML 的 `sch` 与 `brd` 字节，返回需要改值的位号与数值。电阻使用 Ω，电容使用 pF。`verify(pair, ref, q)` 针对重开的双图重新提取身份，只有原理图与 PCB 的实际标称均等于核定目标才通过。两步均不读原件、历史版本、生产 BOM 或模型意见。

先核对实际装配的库、选项、封装、两个焊盘、引脚网络和贴片尺寸。相同料号出现在两张图上时只计一个身份。完整订货号须在厂家规格中匹配，并要求两端都标注、同侧厂家确认、显式选型一致三个条件至少满足一项。额外料号、冲突厂牌、异常封装、禁装标记和已有不一致选型都会否决。精确表之外的已有系列规则还必须满足同侧厂家和独立选型。形成唯一目标以后才读取两端标称，只对数值同步偏离的器件提出修改。

## 来源与精确标称

- 沿用 [12 个 Panasonic 型号](../../independent09/supply/panasonic.json)，只读取规格，不加载上轮供料清单或图纸。新增 Panasonic 0603 电阻依据 [22 Ω](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ3EKF22R0V)、[100 Ω](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ3EKF1000V)、[220 Ω](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ3EKF2200V)、[1 kΩ](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ3EKF1001V)、[4.7 kΩ](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ3EKF4701V)、[4.99 kΩ](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ3EKF4991V)逐型取数。
- Samsung 电容包含 [CL10B104KB8NNNC](https://product.samsungsem.com/mlcc/CL10B104KB8NNN.do)、[CL10B105KP8NNNC](https://product.samsungsem.com/mlcc/CL10B105KP8NNN.do)、[CL21A106KOFNNNE](https://product.samsungsem.com/mlcc/CL21A106KOFNNN.do)。KEMET 电容使用 [C0603C180J5GACTU](https://search.kemet.com/component-documentation/download/specsheet/C0603C180J5GACTU)。电容规格另有额定直流电压约束。更详细的工况和额定功率核验由主流程负责。
- [原件路径和摘要](projects.json)固定两个不同作者的公开设计，均按固定提交复取确认。[GaloisInc 速度表](https://github.com/GaloisInc/BESSPIN-Demonstrator/tree/f825dba97d8588508a9b7859b413fe714b9422bd/hardware/Speedometer)用于开发，实施前已查看器件属性，硬件采用 [CERN-OHL-S-2.0](https://github.com/GaloisInc/BESSPIN-Demonstrator/blob/f825dba97d8588508a9b7859b413fe714b9422bd/hardware/LICENSE)。[juchong iSensor Arduino Shield](https://github.com/juchong/iSensor-Expansion-Boards/tree/5e670bd7394c405d8b37b538bfe311eb344d2ccb/iSensor%20Arduino%20Shield)在求解器冻结后选取，用作独立小样本，仓库采用 [MIT](https://github.com/juchong/iSensor-Expansion-Boards/blob/5e670bd7394c405d8b37b538bfe311eb344d2ccb/LICENSE)。专项以支持的厂家型号检索项目，不推断其在一般设计上的覆盖率。

## 冻结结果

[逐副本记录](report.json)列出所有可注入正值电阻和电容。每个位置作 0.1 倍和 10 倍同步错值各一次，每板加一份原样。先固定程序、来源和全部输入，再使用输入摘要作为盲号。修复过程只收到当份副本。写出后独立重开验证、执行逆操作、逐字节比对未选对象，最后核查原件标称和恢复后的双图。未调用付费模型。

| 样本 | 位号 | 同步错值 | 旧版明确识别标称 | 本版双图正确写回 | 正常误写 |
|---|---:|---:|---:|---:|---:|
| GaloisInc 开发回放 | 16 | 32 | 0 | 32 | 0/1 |
| juchong 独立新设计 | 7 | 14 | 0 | 0 | 0/1 |

旧版对照调用 `one_proof.infer_all`，计唯一且命中真实目标的异议。这个比较仅涉及图内标称层，不包含模型、电路工作点验证和整板放行。两组不能合并。新设计没有提议，写回误修率无分母。

### 同步过期风险

[开发组防护测试](controls.json)含七类负控，每类 16 份。追加冲突备选料号、制造商不符、删除一端料号、封装字段与实体矛盾、禁装标记、焊盘几何异常、两端料号冲突共 112 份，全部停止提议。另以完好板的 6 个非零电阻为目标，同时把两端料号改成同封装的 220 Ω 有效型号。**6/6 都产生错误提议**。这些压力用例只检测提议，未执行写入。双图往往由同一库生成，两个相同的料号可能一起过期。用于真实工程时，单靠双端一致的料号只宜提供局部预览，还须核实独立生产记录、实际工况和整板残留。

### 解封后追加诊断

新设计两张图都采用 `PARTNO` 属性，冻结版没有将其认定为厂家料号字段。[事后复算](post_trial.json)临时允许两端 `PARTNO` 相同且精确命中厂家表，正确生成 2/14 份预览，均为 C3。再加入 Panasonic [ERJ3EKF3162V](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ3EKF3162V) 和 [ERJ3EKF1022V](https://industrial.panasonic.com/ww/products/pt/general-purpose-chip-resistors/models/ERJ3EKF1022V) 后，R1 两种错值也有正确预览，合计 4/14。其他 5 个位置所在支路均有 GND 异议，继续阻止改值。该复算使用已经解封的同一批样本，只在内存中比对，未计为自动写回或独立提升。

## 本机复算

在仓库根目录执行，使用全新输出目录。fetch 从上游固定提交取得原件、许可证和 README，后续阶段完全离线。复跑已知样本不会增加独立设计数。

```powershell
$d = "09_agent/arbscan09/evidence"
$w = "artifacts/recheck-orders"
python -B -X utf8 "$d/part_trial.py" fetch $w
python -B -X utf8 "$d/part_trial.py" freeze $w
python -B -X utf8 "$d/part_trial.py" solve $w
python -B -X utf8 "$d/part_trial.py" grade $w
python -B -X utf8 "$d/part_controls.py" $w "$w/controls.json"
python -B -X utf8 "$d/part_post_trial.py" $w "$w/post_trial.json"
python -B -X utf8 -m pytest -p no:cacheprovider -q $d
```

### 来源排重

逐项核对上一轮的历史仓库、作者、修订、名称、型号、文件摘要、相对布局和引脚连线。下一轮应排除两份已用设计所在仓库，还需排除本次额外接触的 neurogears/peripheral.licksensor、Arcus-3d/cosv、mbovero/ECE5780_2-Axis_Gimbal、dragonmux/OPLSniffer、openretroMGB/OpenRetroMGB。分别因许可未确认、系列碰撞、文件未齐、主组重复筛查和型号别名碰撞而未纳入。
