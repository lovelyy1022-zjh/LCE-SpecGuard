# 解盲后开发回放 · 缺件朝向、制造属性与验收

这里的规则在分析[正式盲测](../proof09/README.md)后开发。整板验收回放只改变通过条件，方向排序实验另行生成手工复核候选。两项都不计入冻结成绩。

## 23 份误修的来源

[逐项变更诊断](diagnose_pose.py)只在评分阶段使用完整参考。对放行失败的工程副本做了 [124 次局部变更核验](pose-errors.json)。23 份来自 12 个电阻位点，包括单故障 9 份、双故障 5 份、三故障 9 份。网络、定值、中心和端点一致仍可能违反整板等价判据。

- p10 的 9 份和 p12 的 10 份在原理图符号方向修正后通过，8 份仅需镜像，11 份需镜像加半转。
- p08 的 4 份都缺少采购标记 DIGIKEY。检查 8 种组合后，仅同时恢复原理图器件、实例与板上器件三处属性通过。
- 独立残留复检另有 3 份错误放行，其中 2 份涉及镜像，1 份涉及采购标记。统计时和主组分开。

## 同一套预览的重新验收

[验收程序](copy_guard.py)要求补件有唯一朝向和独立贴片校准，排除重建对象自身后重新计算依据。对未改动器件上的[微调电阻与欧姆标记](verified_marking.py)和[单接点电源标记、同一信号中的重复引用](contacts/README.md)分别复核，不解除其他异议。证据不完整、绑定漂移、检查点不一致均停止放行。

[回放程序](replay_gate.py)读取冻结 C 的原有检查点，逐字节确认预览一致。288 份判决全部锁定后才打开参考并复核通过件。[逐份记录](replay.json)可用于核对拦截和新增放行的分布。

| 主组指标 | 冻结 C | 解盲后验收回放 |
| --- | ---: | ---: |
| 误修 / 全部放行 | 23/75 | 0/77 |
| 误拒 / 正确预览 | 35/87 | 10/87 (11.49%) |
| 同步错值局部恢复 | 70/72 | 70/72 (97.22%) |
| 同步错值随整板正确通过 | 28/72 | 42/72 (58.33%) |
| 整板正确通过 | 52/204 | 77/204 (37.75%) |
| 三故障整板正确通过 | 1/48 | 1/48 |

原有 52 份正确通过全部保留，拦下 23 份错误，另通过 25 份原本正确的预览。新增通过集中在 p02、p04、p06 各 7 份和 p11 的 4 份。三故障拦下 9 份误修，未新增整板成功。独立残留复检误修 0/22，误拒 2/24。

## 有多个朝向时怎么办

[方向排序实验](rebuild/README.md)从修完断开和错值后的检查点生成单独预览。严格无模板的两个位点分别保留两种和三种姿态。排序首选的 6 份预览均通过参考比对，包括 4 份三故障，自动放行 0 份。主组无同支路子集和附加三故障组各命中两处局部重建，整板等价预览均为零。排序证据包括文字方向、同页习惯和地网多边形边界，没有重铺铜验证。

[新入口](../../scripts/review_proof09.py)分目录保存通过件和人工候选。已在 21 份工程副本核对输出，覆盖 12 板、3 份错误放行拦截与 6 份严格无模板副本。下一轮应先固定验收规则，在全新、包含镜像符号和采购字段的工程上验证，再考虑扩大自动放行范围。

## 复算

先按[完整复现流程](../proof09/howto.md)生成同一父目录下的 main、peer 和 extension。首次使用新的输出目录，保留原始检查点和判决锁。

```powershell
python -B 09_agent/proof_extra09/replay_gate.py decide artifacts/proof09-repro/main artifacts/proof09-repro/gate
python -B 09_agent/proof_extra09/replay_gate.py grade artifacts/proof09-repro/main artifacts/proof09-repro/gate
python -B 09_agent/proof_extra09/diagnose_pose.py artifacts/proof09-repro/main artifacts/proof09-repro/pose-errors.json
python -B 09_agent/proof_extra09/rebuild/replay_ranked.py artifacts/proof09-repro artifacts/proof09-repro/shapes
python -B -m pytest -q -p no:cacheprovider 09_agent/proof09 09_agent/proof_extra09
```

当前诊断命令只用于已解盲样本。原始双图、装配清单、恢复副本和付费请求均保留在本地。
