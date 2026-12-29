# 外部装配表与贴片坐标

输入必须来自被锁定版本随附的装配文件。调用方先核对来源、提交、设计名称及每份文件的 SHA-256，再把字节交给解析器。解析器不生成 BOM，不加载完好原图和注入答案。随板 CAM 记录可能与图纸同源，无法据此确认工厂已经实装。

```python
from production import bom, placement

orders = bom.load(bom_bytes)
locations = placement.register({"front": top_bytes, "back": bottom_bytes}, pair)
for ref, record in orders.items():
    if ref in locations:
        record["placement"] = locations[ref]
```

`pair` 只包含待检 EAGLE XML 副本的 `sch` 和 `brd` 字节。没有某一板面的文件时省略相应键。没有任何坐标源时传入空字典。

## 装配表

- 按列界读取 EAGLE 定宽装配表，另支持 CSV、TSV、分号或竖线分隔的清单，以及单工作表、无合并、无公式的 XLSX。文件上限 4 MB。未知结构、损坏表、空位号及不明确的位号范围抛出 `ValueError`。调用方应撤销该表的自动授权。
- `bom.load(raw)` 以大写位号为键。保留 `label`、`package`、`mpn`、`supplier`、`dnp`、`conflicts` 和 `q`。数量列存在时要与分组展开数一致。缺数量的连续区间、DNP、未知装配状态、重复位号、混合类型或相互矛盾的字段会阻止该行给值。冲突记录留给人工复核。
- 只给纯数字编号的 R 和 C 提取标称。电阻用 Ω，允许明确零欧电阻和常用裸阻值。电容用 pF，无单位的电容数字不按三位码猜值。无法解析时 `q` 为空。装配值以标准 Value 列为准，忽略用户库中可能重名的附加 VALUE 属性。分销商号与厂家料号分开保留。
- 文件内部去重和冲突检查无法替代板上封装与焊盘核验。执行任何恢复前还要检查制造商目录、版本、装配状态和目标板身份，禁止将 DNP 或有冲突的行作为可写指令。

## 贴片坐标

- `placement.load(raw, side="front")` 解析无表头的 EAGLE 六列文件。支持制表符或逗号，依次为位号、X、Y、角度、标称、封装。单独读取始终只产生弱证据。无法解释的单位、面、数字、明显的拼板标记、重复位号或同面重叠中心拒绝读取。纯数字机械位号不能作锚点。
- `placement.register(sides, pair)` 在每个板面独立查找已装、封装一致、双图标称与坐标表一致的锚点。排除目标自身后需至少三个非共线点，三角形面积至少 1 mm²。只接受 EAGLE 原始毫米坐标，正反面分别对应 R、MR。角度按 360° 取模，坐标每轴容差 0.01 mm，角度容差 0.1°。
- 有既存器件的原点、方向、板面或封装不匹配时，整面不作强证明。缺失候选超过 3 个或存在无法绑定的非 R/C 行也会阻止该面升级。未知原点偏移、镜像和拼板不通过试配消除。对未明确标注且位号重编的拼板，调用方仍须核实单板来源。
- 只有 `strong=True` 的结果确认坐标系，单位为 `mm`。返回 `x`、`y`、`rotation`、`side`、`anchors`、`conflicts`、`label`、`q`、`package` 等字段。即使坐标成立，也需要单独核对缺件位号、封装、标称、网络、间距和重建后的双图状态。

## 本地验证

```powershell
python -B -X utf8 -m pytest -q -p no:cacheprovider 09_agent/staged09/production
```

测试使用自建的小型清单和坐标，包含标称歧义、错单位、错角度、锚点不足、共线、重复、拼板和正反面互换。公开工程只在独立筛选流程核验格式和来源，测试目录不保存图纸、原始 BOM 和贴片坐标。
