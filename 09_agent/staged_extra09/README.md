# 缺件专项与日常副本验收

[主组结果](../staged09/README.md) · [误修拦截回放](diagnostic.json)

## 建议入口

沿用[双图与版本绑定格式](../staged09/howto.md)，在仓库根目录运行。输出只在新目录内创建。无坐标表时省略相应参数。

```powershell
python -B 09_agent/staged_extra09/guarded.py input assembly.txt review-run binding.json --front top.txt --back bottom.txt
```

以 `status.json` 和 `review-copy` 为准。内层 `experiment` 保存已冻结流程的全部中间结果，不能把其中的候选直接送产。外层核对重建件的具体型号和封装，若库内含 SPICE 技术属性则转人工检查。验收覆盖范围仍受限于双图电气表达、实际清单与可见几何。

## 仿真属性拦截

在主组解封后发现，p07 的 8 次误放集中在 5 个电容位号。原 BOM 和残余库里有 SPICEMODEL、SPICEPREFIX，但受损图里没有实例的隐藏文字坐标。现有重建没有保留这两项，不能通过原有整板等价检查。没有向程序填入正确答案，也没有放宽参考判据。

针对这类问题增加拦截。重开原始 C 组全部放行副本，以重建动作和库定义独立判断，先封存否决清单再计分。回放拦下 8 份误放，保留全部 54 份正确放行，未新增误拒。回放误修为 0/54，端到端仍为 54/204，三故障 2/48。这项规则针对已知失效模式设计，零误修需要以后续独立留出确认。主组的 8/62 误修率保留。

```powershell
python -B 09_agent/staged_extra09/veto_replay.py artifacts/staged09/main artifacts/staged_extra09/veto
```

## 严格无模板专题

沿用原分类函数。目标没有同种同网实例、同器件集与网络角色实例、同类封装、同类网络角色或隐藏定值依据。仍然允许清单与受损图内的库定义。主组严格子集为空，故额外定向寻找有此类位点的真实工程。每个工程有原样对照，每个符合条件的位点注入双端缺件。若还有两个可注入器件，另做同位号缺件、同步错值与断路联合测试。B 遮挡坐标表，C 允许已验证坐标。两组都采用冻结的修复引擎，独立于上面的事后拦截。先封存所有判决再检查未受损图。各组独立统计，不合并进主测。

[额外样本排重](sources.md) · [开发验证逐案记录](development.json)

额外筛选未找到符合全部独立留出要求的工程。只在此前做过资料预筛的两个项目上验证，使用 2 份正常板、2 份单缺件和 1 份三故障。两组均未改动正常板。

| 开发验证 | B 隐藏贴片表 | C 提供贴片表 |
| --- | ---: | ---: |
| 单缺件局部几何与标称恢复 | 1/2 | 0/2 |
| 三故障整板成功 | 0/1 | 0/1 |
| 端到端成功 | 0/3 | 0/3 |
| 放行总数 | 0 | 0 |

d02 的 R1 在 B 中由残留几何、库定义和 BOM 重建。双端网络、标称及落点均与原件相符，但存在其他接点分歧，且整板 XML 未通过参考验收。提供坐标后可用的独立锚点仅 2 个，不足以通过同面非共线校准。d01 的 C1 无唯一联合几何解，目标面没有合格锚点。现有结果只能确认一个局部恢复实例，严格无模板端到端能力仍待突破。

使用 [固定来源](sources.json) 中 development 的两套副本，按 [来源检查脚本](extra_sources.py) 的布局保存。原始 CAM 文件保持私有，运行下列命令重新求解和核验。

```powershell
python -B 09_agent/staged_extra09/extra_sources.py artifacts/staged_extra09/sources
python -B 09_agent/staged_extra09/strict_trials.py artifacts/staged_extra09/sources artifacts/staged_extra09/development development
python -B 09_agent/staged_extra09/strict_trials.py artifacts/staged_extra09/sources artifacts/staged_extra09/development development --recount
```
