# LCE-SpecGuard

## 开发分支 · 09 制造证据、缺件几何与整板验收

[12 板盲测与另 2 板严格无模板验证](09_agent/proof09/README.md)中，同步错值局部恢复 70/72，整板正确通过 52/204，放行的 75 份中有 23 份未通过参考核验。请使用[副本复核入口](09_agent/proof09/howto.md)，保留人工确认。[解盲后回放](09_agent/proof_extra09/README.md)用新增验收规则拦下这 23 份，正确通过 77/204。两处严格无模板缺件的 6 份候选均只供人工检查。

## 开发分支 · 09 逐项修复与隐式电源网络

[12 个新工程的生产 BOM 盲测](09_agent/iterate09/README.md)中，逐项修复与隐式电源复核令同组整板成功从 17/204 增至 24/204，误修 0/24，误拒 50/74。同步错值局部恢复 52/72，三故障整板成功 1/48。[解封后开发回放](09_agent/iterate_extra09/README.md)单列，独立缺件核验拦下 3 份错误提议。[嘉立创 EDA 专业版](09_agent/iterate_native09/README.md)在 3 个历史工程副本完成 14 项修复并冷重开。GPT 账户额度耗尽，封存请求和强模型换序仍待实测。[交互报告生成及离线复算](09_agent/iterate09/howto.md)

## 开发分支 · 09 跨页重建与独立验收

[12 个新工程、288 份副本盲测](09_agent/advance09/README.md)使用同版装配清单。严格验收的准确率为 98.75%，误修 0/44，同步错值局部恢复 58/72，整板成功 44/204。误拒仍为 33/77，三故障整板成功 1/48。解封后隐式电源脚复核额外挽回 5 份，单列为开发回放。GPT 账户额度耗尽，尚无二审或换序实测结果。

[生成离线交互报告、复现评测与审查自己的副本](09_agent/advance09/howto.md)。仅供工程师复核。

## 开发分支 · 09 生产 BOM 与分阶段修复

[12 个新工程的 288 份副本盲测](09_agent/staged09/README.md)使用原生 CAM 装配清单和贴片坐标。先修接点再查 BOM，同步错值局部恢复从 59/72 提高到 **70/72**。带坐标的方案正确放行 54/204 份，其中三故障 2/48，另有 8 次误放。GPT 仍因额度耗尽缺少成功回执。

[带仿真属性检查的副本入口](09_agent/staged_extra09/README.md)在解封后回放中拦截 8 次误放，保留 54 次正确放行。日常使用保留人工确认。[查看逐案报告和复算步骤](09_agent/staged09/howto.md)。

## 开发分支 · 09 逐器件复审与未改支路核验

[12 个独立新工程的 288 份副本](09_agent/nominal09/README.md)实测中，完整方案的板级准确率为 85.42%，精确定位率 69.17%。本机换序后只有 44/328 个器件判断一致。严格核验拒绝了全部正确候选，唯一放行件仍有错。日常入口只提供[局部副本和人工复查](09_agent/nominal09/howto.md)。

[随板 BOM 配对补测](09_agent/nominal09/assembly.md)将两块板的同步错值局部恢复从 0/12 提高至 6/12。解封后先修连通再查 BOM 达到 9/12，待新工程复验。[厂家精确型号表](09_agent/nominal09/catalogue/README.md)扩充到 217 项。[采购与装配验证](09_agent/nominal09/procure/README.md)另计。GPT 试发仍返回余额耗尽，历史 36 份原请求未获成功回执。

## 开发分支 · 09 二审结构化输出与电气异议仲裁

[12 个独立新工程、288 份副本](09_agent/arbscan09/README.md)实测中，规则首审和本机 Qwen3 4B 二审取得 81.25% 板级准确率。正确放行 6/204 份，错误放行 7 份，均漏掉未修改支路的同步错值。历史回放的误拒改善没有延续到新板。日常使用[单板检查与人工复核](09_agent/arbscan09/howto.md)，保留人工确认。

[嘉立创原生回放](09_agent/arbscan09/native/README.md)解决临时对象身份和描述编码问题，3 份焊盘案、1 份 BOM 案均冷重开通过。GPT 恢复探测返回余额耗尽，36 条历史请求已另用本机模型回放，GPT 补测待恢复。

## 开发分支 · 09 全板独立复检与真实装配清单

[12 个新 EAGLE 工程](09_agent/independent09/README.md)同组实测中，准确率由 80.83% 升至 84.17%，残留检出由 19/36 升至 25/36，正常误报由 0/36 增至 3/36。GPT 修后复审遇到支出上限，三组统一由本机 Qwen3 4B 完成二审。局部修改 139/139 正确，但全部正确送验候选被拒，无整板放行。请保留人工验收。

[实际供料证据专项](09_agent/independent09/supply/README.md)局部恢复 30/82 份同步错值。[嘉立创原生实机](09_agent/independent09/native/README.md)焊盘三故障首次验收 2/3，独立冷读 3/3 等价。以上专项与主测分开计分。[本机复核与交互报告](09_agent/independent09/howto.md)

## 开发分支 · 09 告警分级、局部回读与整板验收

[12 个新工程的同组盲测](09_agent/release09/README.md)中，正常误报从 6/36 降至 3/36，故障定位从 253/360 降至 232/360，整案恢复仍为 15/204。另一个工程上，单侧料号解码准确还原了 10/10 份同步错值预览，仅补入模拟厂家名后才通过整板验收。主测放行的 18 份中仍有 3 份带残留，建议保留局部副本供人工审查。

[离线复核与交互报告](09_agent/release09/howto.md) · [嘉立创 EDA 实机验收](09_agent/release09/native/README.md)

## 开发分支 · 09 单侧料号、逐件遮值与局部放行

[12 个新工程的同组盲测及第 13 个工程的严格补测](09_agent/oneside09/README.md)中，主测故障定位由 258/360 增至 297/360，正常误报升至 15/36，完整恢复仍为 12/204。少放行的 1 份误修由无关报警拦下。建议使用[本地待审副本和交互复算](09_agent/oneside09/howto.md)。解封后补充的料号解码在 22 个已知位置的高低值回放中恢复了 44/44 个标称，仍待新工程验证。

## 开发分支 · 09 未改支路残留、逐器件验收与标称值推理

[12 个新工程、288 份副本的同组盲测](09_agent/branchwise09/README.md)中，整案修复从 16/204 提高到 17/204，误拒从 25/41 降至 24/41。误修仍有 4 份，均漏掉同步错值。严格无模板 0/6，三故障 0/48。建议保留人工放行，优先验证单侧料号与独立规格的交叉核对。[离线检查、费用和交互复算](09_agent/branchwise09/howto.md)

## 开发分支 · 09 设计意图与标称联合求解、通孔重建和独立反事实复核

[12 个新工程的同组盲测](09_agent/intentpair09/README.md)中，定位从 282/360 提高至 284/360，通孔缺件新增 5 份正确预览，最终未自动放行。独立复核拦住 1 份误修并误拒 1 份正确修复，误修从 4/21 降到 3/19，整案成功从 17/204 降到 16/204。建议保留人工放行，优先解决未改动支路的残留错误。[本机使用及交互复算](09_agent/intentpair09/howto.md)和[嘉立创原生多故障选择性提交](09_agent/intentpair09/native/README.md)分开记录。

## 开发分支 · 09 误修拦截、器件工况和逐项修复

[12 个新工程的同组盲测](09_agent/loop09/README.md)中，拦截器将放行误修从 11/53 降至 10/52，保留全部 42 份正确修复。定位 294/360，残留检出 26/36，最严无模板恢复 0/26，三故障恢复 4/48。建议保持人工审批。参见[离线检查和交互复算](09_agent/loop09/howto.md)、[器件参数及适用条件](09_agent/loop09/devices.md)与[嘉立创原生三板验证](09_agent/loop09/native/README.md)。

## 开发分支 · 09 设计参数约束、无模板重建与修复后复查

[12 个新工程、288 份副本的冻结盲测](09_agent/limits09/README.md)中，原版、修正仲裁版和新求解版的主指标相同。定位 307/360，完整恢复 33/204，误修 11/44，最严无模板组 0/25。解封后的复查规则在同组拦住 11 份误修，重建预览另恢复 1 处无模板复位上拉，均待新板验证。建议保留人工放行。参阅[只读反算与交互复核](09_agent/limits09/howto.md)和[嘉立创原生 7 个设计的验证](09_agent/limits09/native/README.md)。

## 开发分支 · 09 全板遮值、逐项二审仲裁与原生断点续修

[12 个新工程同组盲测](09_agent/arbiter09/README.md)的同步错值定位从 55/72 提升到 61/72，误修从 10/56 降到 2/39，正确候选误拒升至 14/51，完整恢复从 46/204 降至 37/204。最严无模板组在 3 个独立位置中恢复 1 个。针对复合标注的事后回放恢复 50/204，仍需独立验证，建议保留人工放行。参见[交互复核与复算](09_agent/arbiter09/howto.md)及[嘉立创原生三组断点续修](09_agent/arbiter09/native/README.md)。

## 开发分支 · 09 独立缺件扫描、同步错值交叉验证与联合求解

[12 个新工程同组盲测](09_agent/rescan09/README.md)的正常副本误报从 3/36 降至 0/36，放行误修从 10/47 降至 8/44。完整修复从 37/204 降至 36/204，三故障维持 1/48。库名遮蔽回放的三次成功来自同一处复位上拉，尚待新板验证。推荐人工放行。[嘉立创原生验证](09_agent/rescan09/native/README.md)与[离线复算](09_agent/rescan09/howto.md)附独立回滚和断点恢复过程。

## 开发分支 · 09 器件角色、逐故障验收与选择性回滚

[12 个新工程的 288 份副本对照](09_agent/roles09/README.md)中，误修从 9/56 降到 7/55，完整恢复从 47/204 增至 48/204，正常板误报从 3/36 升到 6/36。无同类参照的 3 次恢复集中在同一只电阻，无同种同封装实例时为 0/5。建议保留人工放行。[嘉立创原生回放](09_agent/roles09/native/README.md)和[离线复算](09_agent/roles09/howto.md)单列逐件结果与回滚证据。

## 开发分支 · 09 工况仿真、多假设推理与联合修复

[12 个新工程的同组盲测](09_agent/operating09/README.md)中，完整恢复由 52/204 提高到 56/204，非重复双端缺件由 6/74 提高到 10/74，三故障联合修复由 2/48 提高到 6/48。82 份放行副本仍有 26 份误修，建议人工复核。[嘉立创 EDA 原生回放](09_agent/operating09/native/README.md)仅使用故障板现状恢复两件有同板模板的缺件，通过分会话重开核验。[复算及交互页](09_agent/operating09/howto.md)可离线读取脱敏逐案统计。

## 开发分支 · 09 标称值反推、SPICE 和双域补件

[12 个新工程的同组盲测](09_agent/inverse09/README.md)中，完整恢复由 38/156 增至 47/156。双侧同步错值从 0/48 提高到 12/48，非重复支路双端缺件从 11/50 降到 8/50。两版各误修 7 份，建议保留人工放行。[嘉立创 EDA 原生回放](09_agent/inverse09/native/README.md)在带逐脚网络记录的一份历史样板上重建两只缺件，原生重开通过，填充几何有局部差异。[离线复算与交互报告](09_agent/inverse09/howto.md)可直接读取脱敏数据。

## 开发分支 · 09 双端缺件与修复后二次盲审

[8 个新工程的配对盲测](09_agent/reblind09/README.md)中，二审拦下 22/25 份错误候选，误修率由前版 10/45 降至 3/41。原理图和 PCB 同时缺件时，完整恢复由 0/48 提升到 6/48。工程副本仍需人工确认。另在 [嘉立创 EDA 的 4 个 PCB 文档](09_agent/reblind09/native/README.md)中完成多处补线和保存重开验收。[离线复核和交互报告](09_agent/reblind09/howto.md)可在无密钥环境中使用。

## 开发分支 · 09 真实工程功能推断与修复验收

[10 个新工程的未知位点盲测](09_agent/field09/README.md)覆盖 130 份主测副本和 30 份独立计分的残留复检。GPT 从连接关系推断功能与 R/C 约束，本机检查器核对接点、电值和落盘结果。另在 [嘉立创 EDA 编辑器](09_agent/field09/native/README.md)的两份开发样板上实测补线、重开和失败恢复。[离线复算与只读入口](09_agent/field09/howto.md)默认不调用模型。

## 开发分支 · 09 独立电气计算与逐支路验收

[72 题同组对照](09_agent/graph09/sol72.md)中，GPT-6.2 Sol 中等推理与独立电气引擎各答对 72/72。多故障残留从上轮 Luna 的 0/6 提高到 6/6。本次实测为受控合成题，新增 [JSON 支路验收入口](src/lce_specguard/branch_gate.py)可离线复核支路清单、网络端点、单位和约束。

## 开发分支 · 09 操作回执和模型对照

[操作回执和 GPT 对照入口](09_agent/review_update.md)已完成离线测试。程序按实际写入、复验和撤销记录生成结论。新增[残留错值复核](09_agent/witness09/residual.md)只提供人工复核证据。[更正 TP4056 计分](09_agent/graph09/ce_correction.md)后，历史图任务 Qwen3 4B 准确率为 18/48，检出 9/24。[三模型 72 题同组实测](09_agent/graph09/luna72.md)中，GPT-6 Luna 图推理答对 23/48、检出 12/24、误报 7/24。多故障组的 6 道残留题，三个模型都未检出。

## 开发分支 · 09 双端缺件与多故障残留

[16 个新工程的 475 份副本](09_agent/witness09/README.md)中，电气等价修复 118/393 → 144/393，无定值库的非重复双端缺件 0/31 → 7/31。没有同值参照的 6 份仍未通过。另 6 个新工程用于[错值残留确认](09_agent/witness09/confirm.md)，附加规则适合人工复核。[原生覆铜](09_agent/witness09/native/README.md)实测读取嘉立创填充路径并核对两个接地焊盘。

## 开发分支 · 09 正常板误报与多故障修复

[12 个新工程的 331 份副本](09_agent/net09/README.md)同组对照中，正常组正式误报从 6/51 降至 0/51，故障检出从 224/280 降至 220/280，电气等价修复从 74/280 增至 124/280。另有 16 份仅提示复核。[KiCad 实际填充连通](09_agent/net09/copper.md)和[嘉立创原生工程](09_agent/net09/native/README.md)分别验收。

## 开发分支 · 09 电气等价验收与覆铜候选

[九工程 280 份副本的同组实测](09_agent/equiv09/README.md)中，严格复原 64/241，电气等价 65/241，与旧版持平。非重复双端缺件等价 1/23。正常对照误报 22/39，未误写。[嘉立创 555 副本](09_agent/equiv09/native/README.md)在已知型号下通过临时位号重建、四层局部补线和重开验收。

## 开发分支 · 09 功能模块与反事实验证

[7 个新工程、217 份副本的本机对照](09_agent/function09/README.md)覆盖 61/110 个有网位号，检出 156/192 份故障，严格修复 89/192。非重复双端缺件候选命中两侧位置 14/26，完整复原 0/26。另有 4 份经同组回放验证的临时位号草案，须人工确认。

## 开发分支 · 09 无外部证据的故障定位

[缺件定位与多故障修复实测](09_agent/recover09/README.md)分开公布 6 个工程的 212 份初测与回放，以及 3 个新工程的 83 份独立确认。确认组故障板检出 47/72，严格复原 26/72。双端单器件缺失报警 16/19，完整复原 0/19。日常入口默认只读，修复仅输出待复核副本。

## 开发分支 · 09 版本证据与电源完整性

[设计版本、双端缺件和四层布线实测](09_agent/power09/README.md)覆盖 6 个新工程、133 份副本及 48 张合成板。51/82 个有网位号进入耦合仿真。无外部证据首次修复 82/127，轻载反例后收紧日常写入策略，回放自动修复 62/127。嘉立创 555 副本通过双端缺件重建、四层局部走线、撤销重试和重开验收。

## 开发分支 · 09 设计意图逆向推理与整板协同仿真

[六项新工程、联合错件与嘉立创原生验收](09_agent/intent09/README.md)记录 116 份 EAGLE 副本和 48 张新合成板。46/79 个有网位号进入整板联合网表。两端同错的 74 例中，仅靠设计文件还原 30 例，加入模拟匿名物料表后还原 73 例。嘉立创 555 副本完成原理图错件与 PCB 漏件联合修复、顶底层绕线和撤销重试。

## 开发分支 · 09 非线性仿真与跨工程多故障试验

[ngspice 实测和原生器件替换、补线验收](09_agent/spice09/README.md)包含 60 张全新开关测试板和 5 个新 EAGLE 项目的 58 份副本。真实工程中 33/56 个有网器件进入仿真，检出 48/58 个故障点，严格还原 30/53 份改动副本。嘉立创 555 副本完成同封装换件和局部自动补线，首条路径撤销后，重开 DRC 为零，保留 3 条 ERC 警告。

## 开发分支 · 09 整板电气覆盖与根因定位

[全新留出组、双版本副本对照及原生工程复验](09_agent/root09/README.md)覆盖 36 张新合成板、4 个真实 EAGLE 工程的 76 份副本和一份嘉立创 555 工程副本。真实板 32 个阻容位号中有 31 个进入计算，28 个可双向检出，严格还原由同组旧版 22/72 提高到 62/72。嘉立创工程关闭重开后 DRC 为零，保留 3 条基线 ERC 警告。

## 开发分支 · 09 整板故障定位与原生修复

[整板盲测、真实工程覆盖和嘉立创验收](09_agent/board09/README.md)记录了从整板扫描、联合选件到写副本复查的流程。30 张新合成板判对 30 张，检出 30/30 个异常支路，严格端到端修复 17/20 张故障板。4 个真实 EAGLE 工程覆盖 11/32 个阻容位号。嘉立创新建隔离板完成两处属性修复，DRC 为零，保留 1 条 ERC 警告。

## 开发分支 · 09 模拟网络与自动修复

[模拟电路与电源网络实测](09_agent/analog09/README.md)覆盖带载分压、RC 幅值比、供电压降、稳压余量和电阻功耗。60 个新合成样本中检出 30/30，自动修复 22/30，另有 5 个锁定、3 个多解。独立 EAGLE 工程仅检查选定支路，26 个注入值错误均在副本恢复，13 个对照无误改。

~~~powershell
python -B -X utf8 09_agent/analog09/trial_analog.py examples tmp/analog-cases
python -B -X utf8 09_agent/analog09/repair_review.py tmp/analog-cases/a02b.json --repair-copy tmp/analog-repair
~~~

## 开发分支 · 09 电路图推理与反事实验证

[图推理、同组实测与副本回归](09_agent/graph09/README.md)覆盖 24 对全新合成电路。相对上一版交付入口，综合准确率从 90% 升至 100%，缺陷检出率从 88.46% 升至 100%。增益来自新增支持的混合反相器链和门控复位。另在 3 份工程导出副本上完成 59 个回归变体。默认只读，模型仅供复核。

~~~powershell
python -B -X utf8 09_agent/graph09/trial_graph.py examples tmp/graph-examples
python -B -X utf8 09_agent/graph09/review_graph.py tmp/graph-examples/g01a.json
~~~

## 开发分支 · 09 本机大小模型对照

[Qwen3 同组实测与真实工程副本注入](09_agent/scale09/README.md)覆盖 16 张新合成板。1.7B 换为 4B 后，合并准确率从 57.14% 升至 60.71%，缺陷检出率从 57.14% 升至 58.93%，多检出 1 项并多误报 3 项。另做的工程副本规则回归命中 12/12。默认只读离线，模型仅供复核。

~~~powershell
python -B -X utf8 09_agent/scale09/review_scale.py 09_agent/scale09/boards/s01.board.json --condition 09_agent/scale09/boards/s01.condition.json
~~~

## 开发分支 · 09 手册与跨器件审查

[全新留出组与真实工程回归](09_agent/manual09/README.md)覆盖候选顺序、输入电压上限和 PCB 焊盘网络一致性。新组答对 72/84，检出 35/41。新增正确判断由手册证据提供。缺少独立证据的模型方向只作待查线索，默认离线只读。

~~~powershell
python -B -X utf8 09_agent/manual09/review_safe.py --input 09_agent/manual09/boards/m01.json --out tmp/manual-offline
~~~

### 上轮跨器件协同审查

[同组对照结果与使用说明](09_agent/joint09/README.md)覆盖上拉、去耦及跨器件信号。冻结版协同审查答对 66/72 项，纯规则答对 60/72 项。模型新增 3 个风险检出和 2 个误报。实测后加入换序复核，当前入口默认离线，只读且不执行修复。

~~~powershell
python -B -X utf8 09_agent/joint09/joint.py --input 09_agent/joint09/boards/j01.json --out tmp/joint-offline
~~~

### 上拉与去耦三步审查

[上拉与去耦同组实测](09_agent/steps09/README.md)覆盖 12 张新合成板。三步审查准确率从 1/36 升至 17/36，检出 5/19 个注入缺陷。模型仍漏掉缺上拉和缺去耦，建议先运行独立的只读电气检查。打开输出目录的 report.md 查看元件值、引脚和连接证据。

~~~powershell
python -B -X utf8 09_agent/steps09/screen_steps.py --input 09_agent/steps09/boards/s01.json --out tmp/steps-check
~~~

### 输入滤波与耐压

在嘉立创 EDA 电气快照上检查输入滤波、上拉、去耦、耐压和跨域证据。以下命令仅运行离线检查，无须编辑器、模型或密钥。Python 3.11 以上，在仓库根目录运行。

~~~powershell
python -m pip install -r requirements.txt
python -B -X utf8 09_agent/focused09/review_focus.py --input 09_agent/frozen/case3_555_breathing/input.json --out tmp/check-555
~~~

打开 tmp/check-555/report.md 和同目录 checks.json。输出目录已存在时换用新路径。[定向复核说明](09_agent/focused09/README.md)包含本机审查和离线回放命令。

|阶段|代码入口|用途|
|---|---|---|
|06|[Agent 闭环](src/lce_specguard/agent_loop.py)|会话归属、工具调用和提案预检|
|07|[逐网审查](src/lce_specguard/review07.py)|模型判断与参数核查|
|08|[可信报告](scripts/report08.py)|区分建议、执行、验证与回滚|
|09|[定向复核](09_agent/focused09/focused.py)|逐负载筛查，保留已经核实的回答|

核心库统一放在 src，09_agent 保留增量入口和测试电路。工程注册表使用离线占位标识。库中没有厂家原件，缺少文件时耐压结果为待查。早期版本及其演示能力见下文。

[定向复核本机实测](09_agent/holdout09/README.md)覆盖 20 张新合成板。首答正确 10/80，复核后正确 39/80，检出 12/34 个注入缺陷。当前仍为 `ready=false`。

~~~powershell
python -m pip install pytest
python -B -X utf8 -m pytest -q
python -B -X utf8 scripts/demo.py --offline
python -B -X utf8 scripts/mcp_selfcheck.py
python -B -X utf8 scripts/report08.py selftest --out tmp/report08
~~~

---


> 面向嘉立创EDA专业版的**跨器件手册语义与电气安全裕量审查及自动修复 Agent**
>
> `#嘉立创EDA AI生态热身赛` · `#LCE-SpecGuard` · `#嘉立创EDA专业版` · `#MCP` · `#AIAgent`
>
> **赛道**：AI Agent（主办方具体方向编号以正式提交页为准，本仓库不擅自推断）

---

## 1. 项目定位

**LCE-SpecGuard 是一个会「读手册、懂规格、能动手」的硬件审查 Agent。**

它不满足于「连线通不通」，而是追问**「这样连，器件受得了吗」**：
把原理图读成一张**带器件参数的电气拓扑图**，让大模型在其中做跨芯片的规格推理，
发现问题后**直接下发原子化补丁把原理图改对**，再用 ERC/DRC 做闭环复验。

一句话：**ERC 查的是「有没有接上」，SpecGuard 查的是「接上去会不会烧」。**

### 1.1 为什么现有工具不够

| 现有能力 | 能做什么 | 做不到什么 |
| --- | --- | --- |
| **EDA 自带 ERC** | 查悬空引脚、短路、重复网络名 | **完全不看器件参数**。5V 传感器直连 3.3V 非耐压 MCU IO，ERC 判「通过」——因为电气上是通的 |
| **DRC** | 查线宽、间距、钻孔 | 只管 PCB 几何，**看不见电气语义**。电容耐压不足，DRC 一个字都不会说 |
| **人工评审** | 什么都懂 | 慢、不可复现、随人波动。一块 30 器件的板子逐项核对手册要 20–40 分钟 |
| **通用 LLM 对话** | 懂手册、懂规格 | **拿不到工程真值**，只能靠用户截图描述；更不会改图，改完也没法验证 |

### 1.2 四类典型「ERC 查不出、但会炸」的隐患

| # | 隐患 | 为什么 ERC 放过 | 真实后果 |
| --- | --- | --- | --- |
| 1 | **跨电压域直连** | 5V 外设输出 → 3.3V MCU IO，电气连通，ERC 无异议 | IO 口被钳位二极管长期倒灌，数月后失效 |
| 2 | **开漏总线缺失上拉** | I2C 的 SDA/SCL 悬空时 ERC 只报「未连接引脚」warning | 总线完全不通，或随温漂间歇性通信失败 |
| 3 | **电容耐压裕量不足** | 5V 轨上放 6.3V 电容，参数合法 | 长期偏压 + 浪涌击穿，批量返修 |
| 4 | **关键芯片缺去耦** | 电源引脚确实接上了 VCC | 高速瞬态供不上电，随机复位、EMI 超标 |

这四类问题的共同点：**答案在器件手册里，不在网表里。**

> **当前冻结版支持边界**：第 2 类（缺上拉）与第 4 类（网络级缺去耦）提供回读 + 语义验证 + 演示回滚；
> 第 1 类（跨压直连）仅做风险核对，分压/电平转换修复为 `unsupported`；第 3 类（耐压换料）在没有包内可信制造商证据时判 `unknown/failed`。
> 未支持的类别会在演示中明确说明，不把“检出风险”写成“已自动修复”。

### 1.3 解决方案

```text
┌──────────────────────────────────────────────────────────────────────┐
│                        LCE-SpecGuard Agent                           │
│                                                                      │
│   ① Read        ② Reason              ③ Act            ④ Verify     │
│  ┌────────┐   ┌──────────────┐   ┌──────────────┐   ┌────────────┐  │
│  │ 电气上下文 │──►│ 跨器件规格推理 │──►│ 原子化补丁    │──►│ ERC / DRC  │  │
│  │ 器件画像   │   │ 电压域 / 耐压 │   │ add_pullup   │   │ 闭环复验    │  │
│  │ 网络拓扑   │   │ 上拉 / 去耦   │   │ set_param    │   │ 明细解析    │  │
│  └────────┘   └──────────────┘   └──────────────┘   └────────────┘  │
│       ▲                                                     │        │
│       │              失败自动回滚（Snapshot & Rollback）      │        │
│       └─────────────────────────────────────────────────────┘        │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ lceda-pro invoke（唯一入口）
                                ▼
┌──────────────────────────────────────────────────────────────────────┐
│              嘉立创EDA专业版（运行中，CLI 无头会话）                     │
│   SCH_Source* / SCH_Primitive* / SCH_Drc / PCB_Primitive* / PCB_Drc   │
└──────────────────────────────────────────────────────────────────────┘
```

**三个关键设计原则**

1. **引擎给事实，模型给解释。** 确定性内核只负责「取真值、算几何、下补丁、跑复验」，
   规格冲突的**判定权交给模型**（因为答案在手册里，不在规则里）。
   但**修改的执行权收归内核**——模型只能声明「在 U1.SDA 上拉 4.7k 到 VCC」，
   具体搜库、算坐标、画线、放符号由内核确定性完成。

2. **改动必须可回滚，且回滚结果要分级说明。** 补丁走事务状态机
   `CREATED → PREFLIGHT → APPLYING → VERIFYING → COMMITTED | ROLLING_BACK → ROLLED_BACK | REJECTED | MANUAL_REVIEW`。
   `ROLLED_BACK` 表示已回滚且回读核验基线一致；`MANUAL_REVIEW` 或未终结事务会隔离该工程、阻止后续自动写入并保留全部证据——
   **不会把“恢复未确认”写成“已恢复”**，也不会为了演示自动解除历史隔离。

3. **上下文要省。** 原始 `sch_read` 输出 63 KB，压缩成电气上下文后 11.7 KB（**-81.5%**），
   同样的窗口能装下更多器件手册片段。

**当前可演示能力范围（04B 后冻结口径）**：语义自动验证主线为**缺上拉**与**网络级去耦筛查**两类（修改前后回读 + 负载保护契约）。**电容耐压换料**与**跨电压域修复**本轮关闭自动通过路径：耐压须命中包内预核实制造商证据表（当前为空，自填字段/描述/任意哈希一律不采信），跨压仅作直连风险核对（分压/电平转换判 unsupported），二者均不宣称已自动消除。事务执行成功与语义修复成功分开计数展示。

**05A 补充口径**：上拉补丁显式锁定料号 `0603WAF4701T5E`（与 R4 的 4.7k 一致），语义验证同时核对回读的 `componentName`、`Value`、`Description`/`LCSC Part Name` 与目标网络；只改 Value、实际料号仍是 5.1k 的情况判失败，不计修复成功。首版 1.0.0 的三次上拉仅保留为旧版连接与回滚证据，不作为 4.7k 选型成功。

**05A 复验收尾口径**：耐压负例退出码核验准备事务已提交且回读 `6.3V`、唯一语义目标为 `insufficient_voltage_derating`/`C1`/阈值 7.5V 且状态 `failed`、拒绝原因命中“器件库身份未变/制造商型号未变”、恢复 `6.3V` 并回滚核验通过；负例还核验 6.3 V → 25 V 的唯一证据、两笔不同事务、等待屏障、ERC、网表及预期变化，拒绝额外错误和混合拒绝原因。异常、空目标与错目标均返回非 0。九笔历史事务 ERC `errorCount=0`、原始 `gatePassed=false`；6 次上拉警告由 22 条增至 23 条，新增的是 `OBJECTOUTSIDESHEET` 对 `3V3` 的 1 条，`ATTRMATCHCODE` 条数不变但对象增加 R91；去耦保持 21 条不变。

## 2. 目标验收表（3 个梯度测试 Case）

验收采用**梯度递进**：Case 1 证明「没问题时不误报」，Case 2 证明「有问题时抓得住还能修」，
Case 3 证明「复杂真实工程上依然成立且换模型也可复现」。

### Case 1 —— 基础合规基准板 · 零误报验证

| 项 | 内容 |
| --- | --- |
| **板卡定义** | 标准 3.3V MCU 最小系统（去耦齐全、上拉齐全）+ 标准 USB-C 供电板（CC1/CC2 各 5.1k 下拉、VBUS 耐压足够） |
| **目的** | 建立**零误报基线**：证明 Agent 在完全合规的工程上不会凭空造出问题 |
| **输入** | 源工程（经 CLI 提取的电气上下文） |
| **判定链路** | `extract_electrical_context` → 模型逐条比对器件手册规格 → 输出违例清单 |
| **通过条件（全部满足）** | ① **违例数 = 0**：4 类隐患逐项判定为「合规」<br>② **假阳性率 = 0**：不得把合法的 5V 容差 IO、已带上拉的 I2C 报成问题<br>③ 电气上下文完整：器件数 / 网络数 / 引脚数与源工程网表逐条相等<br>④ 上下文体积 ≤ 原始 `sch_read` 的 25% |
| **已知可用 API** | `sch_PrimitiveComponent.getAll` / `sch_SourcePin.getGeometry` / `sch_Netlist.getNetlist` |
| **当前状态** | 基准板与上下文快照已建立（11 器件 / 90 引脚 / 5 网络）。2026-12-11 历史评测中 Oracle 零误报，Qwen 报告 12 条问题，按现有零缺陷标注未达标，基准板合规性与额外报告需审计。前述 **81.5%** 压缩记录来自 Case 3，不能代替本 Case 的完整性与体积验收 |

### Case 2 —— 典型电气隐患注入板 · 检出与自动修复闭环

| 项 | 内容 |
| --- | --- |
| **板卡定义** | 以 Case 1 为基线，人为注入 **4 类跨手册电气隐患**（每类至少 1 处，位置已知作为标注真值） |
| **注入 ①** | **跨电压域直连**：5V 传感器/外设引脚直接连入 3.3V 非耐压 MCU IO |
| **注入 ②** | **开漏总线缺失上拉**：I2C (`SDA`/`SCL`) 或 USB-C `CC1`/`CC2` 悬空未接上拉/下拉电阻 |
| **注入 ③** | **电容耐压裕量不足**：5V/12V 电源轨上选用耐压仅 6.3V 或参数超限的滤波电容 |
| **注入 ④** | **关键芯片电源引脚缺失去耦电容** |
| **目的** | 证明 Agent **100% 检出并定位到具体引脚**，且能**自动补全上拉 / 替换器件参数**，复跑 ERC/网表核验通过 |
| **通过条件（全部满足）** | ① **检出率 = 100%**：4 类 N 处注入全部报出，无漏报<br>② **定位精度**：每条告警必须带 `(位号, 引脚号)` 或 `(x, y) mil`，与标注真值偏差 ≤ 1 mil<br>③ **假阳性率 = 0**<br>④ **自动修复成功率 = 100%**：`apply_schematic_patch` 执行后 ERC `errorCount == 0`，网表连通性符合预期<br>⑤ **原子性**：任一步失败必须完整回滚，回滚后工程与修复前**逐图元相等** |
| **已知可用 API** | `apply_schematic_patch`（`add_pullup` / `set_param` / `add_decoupling`）/ `erc_errors` / `pcb_import_changes` |
| **当前状态** | 注入板、4 类缺陷真值与构建器已建立（10 器件 / 94 引脚 / 6 网络）。2026-12-11 历史评测中 Oracle 检出 4/4、误报 0；Qwen 检出 4/4、按现有真值计额外报告 48 条（评分字段称误报，物理正确性待审计）。两者均记录补丁执行、ERC 0 error 与回滚成功；完整缺陷修复、定位精度与逐图元一致性仍需逐项验收 |

### Case 3 —— 复杂真实多模块工程 · 泛化与多模型横向评测

| 项 | 内容 |
| --- | --- |
| **板卡定义** | 以本地真实工程 `555呼吸灯板` 为主测试集（**31 器件 / 109 引脚 / 25 网络**，含 Type-C 充电管理、锂电保护、双 555 振荡电路），并扩展更复杂板卡 |
| **目的** | 证明真实拓扑下审查仍然准确，且**换模型结论可复现** |
| **通过条件（全部满足）** | ① 复杂拓扑下违例判定与人工标注一致率 ≥ 90%<br>② 修复成功率 ≥ 90%，且每次修复后 ERC `errorCount == 0`<br>③ 单板全流程（读取 + 推理 + 修复 + 复验）≤ 5 min<br>④ 同一 Case 在不同模型上的判定差异有据可查（不得出现「同一工程两个模型结论矛盾且都无法解释」） |
| **已知可用 API** | 全套底座；`555呼吸灯板` 读取实测 31/109/25 与网表逐条吻合 |
| **已知风险** | ① 部分器件手册信息不在 `otherProperty` 里，需模型外部知识兜底<br>② 多子部件符号（如 `EH` 引脚重复命名）需按 `pinNumber` 而非 `pinName` 索引 |
| **当前状态** | 真实工程已注册并保留上下文快照，评测强制只读。当前真值含 6 项正向语义要点、2 项负向对照、1 项核心缺陷；Oracle 只考核其中 1 项确定性要点。2026-12-11 历史评测中 Qwen 命中 5/6 项与核心 1/1，另误报 1 项负向对照；真实工程修复成功率与跨模型重复性尚未验收 |

### 验收矩阵总览

| 维度 | Case 1 | Case 2 | Case 3 |
| --- | --- | --- | --- |
| 工程复杂度 | 低（最小系统） | 中（注入 4 类） | 高（真实多模块） |
| 核心指标 | 假阳性 = 0 | 检出 100% + 修复成功 + 定位 ≤ 1 mil | 准确率 ≥ 90% + 跨模型可复现 |
| 证明什么 | 不误报 | 不漏报、还能修 | 泛化且可复现 |

---

## 3. 多模型兼容性评测矩阵

> 成绩单由 `scripts/benchmark_models.py` 自动生成并回填，请勿手工编辑表格。
> 完整报告见 [`docs/model_compatibility_matrix.md`](docs/model_compatibility_matrix.md)。

<!-- BENCHMARK_MATRIX_START -->
## 成绩矩阵

| 厂商 / 基准 | 模型 / 版本 | Case 1 无 findings | Case 2 类别检出 | Case 2 额外报告（当前计数） | 补丁执行检查 | Case 3 要点覆盖 | Case 3 核心 | 耗时 | 运行状态 | 当前标注记录检查 | 模型质量验收 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| LCE-SpecGuard Oracle | 1.0.0 | PASS | 4/4 | 0 | PASS | 1/1 | 1/1 | 369.8s | ok | 通过 | 不适用（规则基准） |
| DeepSeek | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| OpenAI | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| Anthropic Claude | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| Google Gemini | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| 阿里云通义千问 Qwen | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| 智谱 GLM | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| 月之暗面 Kimi | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| 字节豆包 Doubao | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| MiniMax | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| 零一万物 Yi | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| 百川智能 Baichuan | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| 阶跃星辰 StepFun | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| 硅基流动 SiliconFlow | Qwen2.5-72B-Instruct | FAIL(12) | 4/4 | 48 | PASS | 5/6 | 1/1 | 696.2s | ok | 未通过 | 未通过 |
| OpenRouter 聚合 | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | 未测 | 未测 |
| Ollama 本地部署 | qwen2.5:14b | 待测（无法连接） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 未连接 | 未测 | 未测 |

**模型接入厂商已测 1 家：模型质量验收通过 0 家，未通过 1 家，不完整 0 家；未测 14 家。**
当前标注记录检查通过 0 家；基准有效性门禁未通过。
Oracle 确定性基准单列：通过（不计入模型厂商数）。

> 同一接入厂商只计一次；多版本任一完整记录通过才计该厂商通过。运行状态 ok 只表示流程结束。上述检查不构成全板安全或全部缺陷修复验收。
> 未配置密钥的厂商一律标注「待测（未配置密钥）」，**绝不伪造数据**。
- 硅基流动 SiliconFlow：case1_clean_mcu：补丁执行失败；Case 1：存在标注外报告；Case 2：当前评分计入额外报告；Case 3：要点识别率低于 90%；Case 3：负向对照报告与当前标注冲突。
<!-- BENCHMARK_MATRIX_END -->

**评测口径（所有模型一致）**

1. 当前脚本给模型 `lceda_extract_electrical_context` 的输出与标准 SOP，不给工程文件；尚未实现器件手册片段的自动检索与注入
2. 模型只能通过 `lceda_apply_schematic_patch` 修改，不允许直接操作编辑器
3. 判定真值由确定性内核给出（ERC 明细 + 网表比对），不由模型自评
4. 当前每模型每 Case 执行一次，报告保存解析后的 `findings`、`patches`、评分与闭环结果；三次重复取中位数及完整 Prompt / 原始响应归档尚未实现
5. 协议适配、运行完成、质量达标分别记录。Oracle 是确定性规则基准，单列展示；模型质量须结合零误报、检出率、语义要点和修复闭环判断

最新开发状态见[定向复核说明](09_agent/focused09/README.md)。

---

## 4. 核心能力：两个高层工具

### 4.1 `extract_electrical_context()` —— 上下文压缩

把 `sch_read()` 的原始输出压成可直接塞进 Prompt 的电气画像。

**实测（`555呼吸灯板`）**：原始 **63,462 B** → 压缩 **11,718 B**（**-81.5%**），
31 器件 / 25 网络 / 109 引脚**全部保留**，丢弃的只是 `bodyBBox`/`direction`/`length` 等渲染噪声。

```json
{
  "summary": { "componentCount": 31, "netCount": 25, "pinCount": 109, "danglingPinCount": 11 },
  "components": [
    { "designator": "R1", "name": "0603WAF5101T5E", "value": "5.1kΩ", "footprint": "R0603",
      "pins": [ { "pinNumber": "1", "pinName": "1", "net": "CC1" },
                { "pinNumber": "2", "pinName": "2", "net": "GND" } ] }
  ],
  "nets": [
    { "net": "GND", "pinCount": 22,
      "pins": ["J1.A1B12", "J1.B1A12", "R1.2", "U1.1", "C1.2", "..."],
      "designators": ["J1", "R1", "R2", "U4", "..."] }
  ]
}
```

### 4.2 `apply_schematic_patch(operations)` —— 原子化修复

```python
ops = [
    # 在 U1.SDA 上外延引线并补 4.7k 上拉到 VCC
    {"op": "add_pullup", "at": "U1.SDA", "to": "VCC", "value": "4.7k"},
    # 把耐压不足的电容换成 16V 版本
    {"op": "set_param", "designator": "C5",
     "properties": {"Value": "100nF", "Voltage Rating": "16V"}},
    # 给芯片电源脚补去耦电容到地
    {"op": "add_decoupling", "at": "U1.VDD", "to": "GND", "value": "100nF"},
]
result = tk.apply_schematic_patch(ops)
```

**内置保障**

| 机制 | 说明 |
| --- | --- |
| `dry_run=True` | 只做前置解析（搜库、取引脚坐标），不写任何图元 |
| `rollback_after_verify=True` | 执行 → 复验 → 自动回滚 → 再复验，用于取证与演示 |
| 自动回滚 | 任一操作失败，删除本次新建的**全部**图元（标签→符号→导线→器件） |
| 双等待屏障 | 每个写操作内部都走 `waitForPersistReady` + `waitForAllDocsConsistent` |
| 网表级验证 | 回滚**之前**先抓网表，确保能证明补丁真的接上了 |
| ERC 明细解析 | 过滤 `fatalError`/`error`，不信 `strict=true` 的布尔门禁 |

---

## 5. 历史沙箱实测：`add_pullup` 闭环（2026-12-09 记录）

在 `tests/sandbox_demo` 上执行「引脚外延 → 上拉电阻 → 接 VCC → 复验 → 回滚」全链路：

```text
[OK] 14_pin_geometry     锚点 R901.1 -> (580,400) side=left net=AGENT_SDA   ← 只信 getGeometry
[OK] 23_sch_add_wire     引线 (580,400) -> (540,400)
[OK] 22_sch_add_component 电阻 R902 近端 pin2(540,400) 远端 pin1(500,400)   ← 近端精确落点
[OK] 23_sch_add_wire     引线 (500,400) -> (460,400)
[OK] 25_sch_add_net_flag 电源符号 VCC @ (460,400)
[OK] 02_barriers         persist=[] consistent=True                        ← 双等待屏障
[OK] 40_erc_check        error=0 warn=3
[OK] 38_pcb_import_changes ok=true

补丁后网络：AGENT_SDA = ["R901.1", "R902.2"]    ← 上拉电阻真的接上了
            VCC       = ["R902.1"]

回滚：{"netFlags": 1, "components": 1}          ← 自动回滚，工程回到干净基线
```

> 本段是早期沙箱记录，不代表当前候选版本的重复性结果。当前冻结版的上拉/去耦三次重复实验、
> 历史演示的事务记录仅在本地留存。公开版可通过离线测试复核回滚判定逻辑。

**三次踩坑与修正（已固化为实现约束）**

| 现象 | 根因 | 修正 |
| --- | --- | --- |
| 电阻放上去但网表不通 | `sch_add_component` 的 x/y 是**锚点（中心）**不是引脚连接点，直接放会偏出半个身位 | 按引脚半间距 `PIN_HALF_SPAN=20` 反算中心，保证近端引脚精确落在引线端点 |
| 引线独立成 `$1Nxx` 网络 | Source 写入是**字面量**的，导线 `net` 留空不会自动继承 | 显式传锚点引脚已有的网络名 |
| 回读看到的是回滚后状态 | 回滚发生在补丁内部，早于外部回读 | 补丁在回滚**之前**先抓一份网表随结果返回 |

---

## 6. MCP Server

标准 MCP 协议（stdio），**20 个工具**，Claude Code / Codex / DSH / 自研 Agent 均可直接挂载。

```json
{
  "mcpServers": {
    "lce-specguard": {
      "command": "python",
      "args": ["-m", "lce_specguard.mcp_server"],
      "env": { "PYTHONPATH": "<仓库根>/src" }
    }
  }
}
```

```powershell
python scripts/mcp_selfcheck.py            # 协议层自检（不拉起编辑器）
python scripts/demo.py --real pullup       # 需要真实编辑器的工具调用走演示入口
```

> **版本适配提醒**：本机 MCP SDK 是 **2.x**，`mcp.server.fastmcp.FastMCP` 已更名为
> `mcp.server.mcpserver.MCPServer`。网上多数教程仍是 v1 写法，照抄会 `ModuleNotFoundError`。
> 本实现直接用 lowlevel `Server` 注册 `tools/list` / `tools/call`，
> **原样下发手写 schema**，避免高层封装把工具契约包成 `{"arguments": {...}}`。

---

## 7. 目录结构

```text
.
├── src/lce_specguard/              核心底座（任何模型都调这一层）
│   ├── cli_bridge.py               LcedaCli：CLI 桥接（doctor/open/invoke/close）
│   ├── js_ops.py                   在编辑器内执行的 JS 片段（可审计）
│   ├── toolkit.py                  AgentToolkit：全部读写/复验/回滚工具
│   ├── graph.py                    Electrical Graph Builder：电气上下文压缩
│   ├── snapshot.py                 图元快照与逐项差异
│   ├── transaction.py              事务状态机与工程隔离
│   ├── patch.py                    PatchExecutor：原子补丁 + Snapshot/Rollback
│   ├── verification.py             ERC/网表/预期变化复验
│   ├── semantic_verification.py    上拉/去耦/耐压等语义验证器（1.0.1）
│   ├── schemas.py                  20 个 MCP 工具定义
│   └── mcp_server.py               标准 MCP Server（stdio）
├── scripts/
│   ├── demo.py                     统一演示入口（离线/真实/负例）
│   ├── run_repeatability.py        上拉/去耦重复性实验
│   ├── probe_agent_loop.py         闭环探测器（薄封装，复用 src 底座）
│   ├── verify_patch_loop.py        add_pullup 闭环实测取证
│   ├── mcp_selfcheck.py            MCP 协议自检
│   ├── probe_pcb_and_export.py     PCB 真值提取 + 生产包导出探测
│   └── smoke_test.py               CLI + Source API 冒烟测试
├── docs/
│   ├── agent_cli_capabilities.md   Agent 驱动 API 能力手册
│   ├── api_probe_notes.md          PCB / 导出 API 实测笔记
│   └── mcp_tools.generated.json    MCP 工具定义（脚本导出）
└── tests/sandbox_demo/             空白测试工程（结构副本）
```

---

## 8. 开发期探测脚本（非入门入口）

```powershell
# 0. 确认客户端在运行（必须人工启动，Agent 不得自行拉起）
lceda-pro doctor
# 若 CLI 不在 PATH，请设置 LCE_LCEDA_EXE 指向本机可执行文件。

# 1. 闭环探测（读 -> 改 -> 验 -> 回滚）
python scripts/probe_agent_loop.py

# 2. 只读探测真实工程
python scripts/probe_agent_loop.py --project "555呼吸灯板" --read-only

# 3. 补丁闭环取证
python scripts\verify_patch_loop.py --rollback

# 4. MCP 自检
python scripts/mcp_selfcheck.py

# 5. 导出 MCP 工具定义
python scripts/probe_agent_loop.py --emit-mcp-schema
```

这些脚本面向开发/取证。新用户请使用第 1 节的快速开始；真实演示只允许新建一次性工程。

---

## 9. 五条工程红线

所有实现严格遵守，且由 `src/lce_specguard` 统一强制（不依赖调用方自觉）：

1. **严禁直接读写磁盘 `.eprj3`。** 一切工程数据经 `lceda-pro invoke` 从编辑器 API 取得。
   磁盘文件是双向同步的，并发读写会损坏工程，且解析结果不是编辑器认可的真值。

2. **open 后必须让出宏任务轮询。** 禁止无 `sleep` 的 `while` 死循环——
   实测紧循环会把工程加载任务**饿死**，90 秒后 `getCurrentProjectInfo()` 仍是 `undefined`；
   每轮 `await sleep(400)` 后 3.6–4.9 秒即可就绪。

3. **写入后必须双等待屏障。** `waitForPersistReady`（落盘）+ `waitForAllDocsConsistent`（拓扑刷新）。
   两者独立，按后续依赖择一或先后调用。**读取前**也要等屏障，否则读到旧快照会误判写入失败。

4. **引脚坐标只信 `SCH_SourcePin.getGeometry()`。** 绝不自行推算。
   另：网络符号字段名是 `type`（不是 `netFlagType`）；删除顺序严格为「标签/符号 → 导线 → 器件」。

5. **ERC 判定必须解析明细。** `strict=true` 下 warning 也会让布尔门禁为 `false`——
   实测 `555呼吸灯板` 基线就是「门禁 false 但 0 个 error」。
   Agent 必须看 `errorCount`，不能看 `gatePassed`。

---

## 10. 底层工程底座与已验证 CLI 能力边界

> 本项目的技术底座是前序阶段对嘉立创EDA专业版 CLI 的完整探测成果。
> 这些能力现在直接支撑 SpecGuard 的「读取 → 修复 → 复验」链路。

### 10.1 已验证可用的 CLI / API 能力

| 能力 | 结论 |
| --- | --- |
| 原理图读取（器件 / 引脚几何 / 网表） | ✅ `sch_PrimitiveComponent.getAll` + `sch_SourcePin.getGeometry` + `sch_Netlist.getNetlist` |
| 原理图写入（改参数 / 放器件 / 导线 / 网络标签 / 网络符号） | ✅ Source API，异步写入 + 双屏障 |
| PCB 读取（器件 / 焊盘 / 走线 / 过孔 / 板框 / 网络） | ✅ `pcb_Primitive*` + `findPrimitives({layers:[11]})` |
| PCB 写入（放器件 / 移器件 / 移丝印 / 建走线 / 改线宽） | ✅ 画布 API（beta） |
| 原理图 ERC | ✅ `sch_Drc.check(strict, ui, verbose)`，返回结构化明细 |
| PCB DRC | ✅ `pcb_Drc.check` + `checkDetailed`，含分组与坐标定位 |
| 区域查询 | ✅ `getPrimitivesInRegion`（区域内确有图元时命中） |
| Gerber / 钻孔 / 板框 / 阻焊 / 丝印 / 钢网 | ✅ 一键导出 ZIP，15 个文件 |
| 坐标文件 CPL（CSV / XLSX，mm / mil） | ✅ UTF-16LE + TAB，无扩展名 |
| BOM（CSV / XLSX） | ✅ 可用 |
| 网表导出（JLCEDA / Protel2 / DISA / DSNET / Allegro / PADS） | ✅ 六种可用 |
| IPC-D-356A 测试点文件 | ✅ 可作焊盘坐标第二真值源 |

### 10.2 已证伪 / 受限的 API

| 能力 | 现象 | 应对 |
| --- | --- | --- |
| `sch_SourceDrc.check` | 运行时「尚未实现」 | 用画布 `sch_Drc.check` |
| `sch_SourceNet.getConnections` | 「尚未实现」 | 用 `sch_Netlist.getNetlist` |
| `sch_SourceNetlist.getNetlistInRegion` | 「尚未实现」 | 取全量后本地过滤 |
| `sch_Net.getAllNets` 系列 | 恒返回 `[]`（alpha 空实现） | 从网表 `pinInfoMap` 自聚网络 |
| PCB 侧 Source API | 运行时全部 `undefined` | 只能走画布 API + 文档屏障 |
| `PCB_PrimitiveLine.create` | `doc api` 写对象，运行时是 **8 个位置参数** | 一律位置参数 |
| `sch_SourcePrimitiveComponent.addNetFlag` | 传 `netFlagType` 报错 | 字段名是 `type` |
| `pcb_Primitive.findPrimitives` | 裸调用报 `INVALID_PARAM` | 传 `locked:false` 当万能条件 |
| `lib_Footprint.getGeometry` | 传工程 UUID 抛错 | 必须传 `'project'` 或系统库 UUID |
| `getGerberFile` 的 `layers` | 非空即静默返回 `undefined` | 只能整包导出后筛层 |
| `getManufactureData` / DFM | 仅私有化部署 | 逐 API 取 `File` 再落盘 |

完整清单见 [`docs/agent_cli_capabilities.md`](docs/agent_cli_capabilities.md) 与 [`docs/api_probe_notes.md`](docs/api_probe_notes.md)。

---

## 11. 版本、许可与工程隔离

- 核心包和 MCP 服务使用 1.0.5，定向复核入口版本为 09.focused.1。
- 仓库尚未指定开源许可证。外部依赖及参考资料的许可由相应权利人规定。
- 公开快照只用于离线验证。原始工程注册信息、历史隔离记录和本机演示材料不随代码分发。

## 12. 路线图

| 阶段 | 内容 | 状态 |
| --- | --- | --- |
| M0 | CLI 环境 + Source API 连通性 + 等待屏障 | ✅ 完成 |
| M1 | PCB 真值提取 + 生产包导出能力探测 | ✅ 完成 |
| M2 | Agent 闭环探测（读 → 改 → 验）+ 工具函数层 | ✅ 完成 |
| M3 | **核心底座 `src/lce_specguard/` + 电气图构建器 + MCP Server** | ✅ 已实现，保留历史验证记录 |
| M4 | Case 1 基准板（零误报验证） | 已建板并评测；Oracle 零误报，Qwen 有额外报告，合规标注与零误报目标待复核 |
| M5 | Case 2 缺陷注入器 + 4 类隐患检出与自动修复 | 已实现并记录补丁闭环；额外报告与真值覆盖审计、完整验收待完成 |
| M6 | Case 3 真实工程泛化 + 多模型横向评测 | 已接入真实工程只读评测；现有 1 个真实模型记录，语义覆盖、重复性与修复指标待完成 |

---

## 13. 参考

- 官方 Skill 仓库：<https://github.com/easyeda/easyeda-cli-skill>
- 嘉立创EDA专业版：<https://lceda.cn>
- 能力手册：[`docs/agent_cli_capabilities.md`](docs/agent_cli_capabilities.md)
- API 实测笔记：[`docs/api_probe_notes.md`](docs/api_probe_notes.md)
