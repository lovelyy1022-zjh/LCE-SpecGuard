# proof09 新工程与制造证据

本轮从既有历史排除集以外的公开 EAGLE 设计中登记了 433 个预筛仓库，采用 12 个不同仓库所有者的工程。历史排除包括 iterate09 及以前的仓库、提交、已读双图摘要、项目名和已登记布局与连线签名。最终还核对本轮工程相互独立，每个工程有 24 份可唯一序列化的故障或对照输入。筛选只看制造证据、结构与注入可用性。

[来源清单](sources.json)中的每组双图和配套材料都取自同一上游提交。文件来自公开制造交付资料，未通过完好双图反向制作 BOM。制造文件能证明资料随设计提供，采购、贴装和实物通电情况没有逐板确认。

| 工程 | 生产清单与同版佐证 |
| --- | --- |
| p01 至 p05 | 各自原始 CAM 制造包内的 Assembly 清单、贴片表和 Gerber。p03 有正反两面，其余四板各一面 |
| p06 | 同名 Chessbot_v8 DigiKey 订单用清单及对应压缩包内顶层铜箔文件 |
| p07、p09 | 同名 CAM 制造包内的 Assembly 清单和 Gerber，无贴片表 |
| p08 | 发给装配方的 observer rev_a 压缩包，含原始 BOM 和顶层输出。清单与同目录独立文件逐字节相同 |
| p10 | StmPulse V1 原始清单和同版 Gerber 包，设计文件沿用上游 InProgress 命名 |
| p11 | iridia-tam 主板独立清单和主板 Gerber 包。未使用同项目的左右板 |
| p12 | IGBT 驱动板独立清单和制造目录顶层铜箔文件。上游目录说明将该设计指向 pcb-cam-v1 |

## 输入核对

- 12 个工程有 263 个符合注入条件的 R/C 位号，全部可按清单核对定值。对照原板检查版本时，先排除清单有板外位号、未列可注入器件或可读目标定值不一致的候选。未凭参考图补充缺失字段。
- 整板结构预检中 p10、p11 为多页设计。沿用旧分类器，7 个位号属于 `noPeer`，严格 `templateFree` 为空。前者使用较宽条件，不能作为严格无模板成绩。
- 清单中的 `manufacturing.container` 存在时，记录上游 ZIP 的实际路径、URL 和 SHA-256。内层成员的 `path` 为包内路径，`url` 指向容器，摘要按成员原始字节计算。p06 的清单单独保存于仓库，制板凭证来自容器。读取过程不按 ZIP 提供的路径向磁盘解压。
- 总计 24 份双图、12 份 BOM、6 份贴片表，另检查每板制板证据。以原始字节复核摘要后再调用 [normalize](partlist.py)。仅 p11、p12 用到单件 Part 表头及定宽分栏转换。保留重复行、附加列和装配冲突。其余清单字节不变。三个对照方案均使用该读取入口。

## 公开复核

在开发克隆根目录下执行。已有内容与来源不同则停止，原始设计与制造资料仅存在本地。

```powershell
python -B 09_agent/proof09/sources/fresh_proof.py artifacts/proof09/sources --fetch
python -B 09_agent/proof09/sources/fresh_proof.py artifacts/proof09/sources --verify-upstream
python -B 09_agent/proof09/sources/fresh_proof.py artifacts/proof09/sources
python -B -m pytest -q -p no:cacheprovider 09_agent/proof09/sources/test_fresh_proof.py
```

前两条命令均使用固定提交复取。无网络时第三条只核验本地输入、历史清单及结构签名。上游归档与其内部制造文件需在联网时复核。
