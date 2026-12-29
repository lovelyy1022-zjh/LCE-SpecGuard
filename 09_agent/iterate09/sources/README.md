# iterate09 生产装配来源

本组保留 12 个不同仓库所有者的 EAGLE XML 设计。每个设计的原理图、PCB、外部清单和制造证据均绑定至同一上游提交。仓库所有者作为独立来源的代理，无法核实每位实际绘图者的身份。

清单来自上游已发布的原始文件。优先采用 CAM 装配目录或供应商专用格式，其余要求有同设计同修订的贴片输出或 Gerber 配套资料。具体分类和证明路径见 `sources.json` 的 `manufacturing.kind` 与 `proofs`。Gerber 说明设计包含制造资料，无法确认厂商已接单或完成装配。未从完好图生成任何清单。

| 主要依据 | 工程 | 数量 | 核对方式 |
|---|---|---:|---|
| 供应商专用清单 | p08、p11 | 2 | 同版 SEEED 或 JLC SMT 格式，另附贴片或 Gerber 输出 |
| 装配输出目录 | p04、p05、p06 | 3 | SMD Assembly 或 CAM Assembly，另附同修订 Gerber 或原始贴片表 |
| 对应贴片输出 | p03、p07、p09、p10 | 4 | 设计名或封装修订目录与配套 .mnt 文件一致 |
| 配套 Gerber | p01、p02、p12 | 3 | 设计名或同修订生产目录一致，未将普通清单当作供应商格式 |

12 个设计合计 321 个可注入位号。每个都在相应清单内，315 个有可直接核对的标称值，其余 6 个仅核实位号。3 个设计有多页原理图，2 个设计各有一个符合既有严格无模板条件的候选。该统计为整板预检，实际注入覆盖由盲测协议决定。仅 p05 和 p06 提供可直接读取的贴片表。

- `screened` 保存预筛仓库、可用版本及读取到的双图摘要。历史库对照包括 advance09 的作者、仓库、设计别名、文件、布局与连线签名，另补齐上轮补充来源。每个项目包含一套同名同目录双图。
- `structure` 记录完整设计的结构预检。可注入 R/C 至少 4 个，至多 120 个，所有可注入位号均在随板清单内。清单无板外位号，所有可解析的目标标称值与原板匹配，且每板至少匹配两个。无法解析、冲突或未装的条目保留原样，不补数值。
- 仅可直接解析的 CAM 贴片表作为输入。其余贴片文件仅用于证明制造来源。无坐标时 `read_placements` 返回空字典。制造凭证与本地原始资料均不直接进入结果评分。
- 冻结前按照既有 `single_inputs.variants` 的每板 24 例进行序列化唯一性预检。只检查输入摘要，不读取求解器和评测结果。

在开发克隆根目录执行下列命令。外部原件仅保存在本地，不随代码发布。已有文件与预期不同时停止，保留原件。

```powershell
python -B 09_agent/iterate09/sources/fresh_iterate.py artifacts/iterate09/sources --fetch
python -B 09_agent/iterate09/sources/fresh_iterate.py artifacts/iterate09/sources --verify-upstream
python -B 09_agent/iterate09/sources/fresh_iterate.py artifacts/iterate09/sources
python -B -m pytest -p no:cacheprovider -q 09_agent/iterate09/sources/test_fresh_iterate.py
```

`--fetch` 和 `--verify-upstream` 按固定提交读取 GitHub 归档，核验归档版本、成员路径、摘要和制造凭证。无参数的离线检查核对清单、双图布局、装配表和已登记贴片表。无网络时无法再次确认上游可用性。
