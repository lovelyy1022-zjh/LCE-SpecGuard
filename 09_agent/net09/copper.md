# KiCad 已填充铜区的连通性检查

独立工具 [copper.py](copper.py) 读取 KiCad 板文件保存在 `filled_polygon` 中的铜形状，参照 [KiCad 板格式说明](https://dev-docs.kicad.org/en/file-formats/sexpr-pcb/) 和 [KiCad S 表达式定义](https://dev-docs.kicad.org/en/file-formats/sexpr-intro/)。仅有区域边界、缺少保存的填充时停止分析。修改过工程后应在编辑器内重新填充并保存，再运行检查。工具无法验证填充缓存是否过期。

## 单板实测

使用 [KiCad 9.0.2 官方示例 flat_hierarchy](https://github.com/KiCad/kicad-source-mirror/blob/5526fba124bcbb1bdf626614248b5a73aa5b5123/demos/flat_hierarchy/flat_hierarchy.kicad_pcb)。源板及注入副本未入库。文件 SHA-256 和两次一致的结果见 [copper_result.json](copper_result.json)。这是单独的 KiCad 连通性验证，未计入 EAGLE 故障评测。

源板含 241 个电气焊盘、7 个过孔、1 个普通覆铜区和 176 个泪滴区，合计 179 个已填充多边形。以下两种对照只在内存中改变普通覆铜，保留原走线、焊盘、过孔与泪滴。

|几何条件|焊盘网络分裂数|最少补连数|
|---|---:|---:|
|读取原板保存的填充|0|0|
|局部断连，移除首个接触焊盘及其外扩 0.10 mm 内的普通覆铜|1|1|
|去掉全部普通覆铜|1|40|

局部断连目标按层名、焊盘边界排序，先选择首个与普通覆铜相交的有网焊盘。最少补连数取每个网络所处的物理连通分量数减一后求和。40 条是理论下限，未执行自动布线。原板中 41 个焊盘层面与普通覆铜接触，39 个呈现分离辐条特征。按焊盘外扩 0.04 mm 处的填充交线估计，至少两段且占周长不足 85% 时计入，不能据此判断热性能。

## 方法与限制

分层构建走线、焊盘、钻孔环及填充的几何图。先扣除钻孔，保留孔洞，分离互不连通的区域。用空间索引找同层重叠和边界接触，再通过导通过孔和镀孔连接跨层铜。检查分裂焊盘网络、混合网络连通分量、孤立区域和接触焊盘。不同层只有几何投影重叠时不会直接相连。纯点接触不计入连接。尺寸单位为毫米。

当前支持直线、起点与中点及终点确定的圆弧、圆钻及矩形、椭圆、圆形和圆角矩形焊盘。扩展支持矩形锚点与实心零线宽直边多边形合成的连通异形焊盘，以及尺寸匹配的居中椭圆非镀槽钻。圆弧中心线的折线近似弦误差上限为 0.0001 mm，缓冲区和圆形边缘仍有多边形近似。弧线退化、无法支持的异形或孔结构会报错。原板的 19 个铜层文字图元没有入图，几何结果不作为完整 DRC 或生产验收。此工具不推算 EAGLE 轮廓内的实际铺铜。

## 扩展开发验证

初版遇到异形焊盘与弧形走线时拒绝处理。针对这两类输入扩展后，对同版本的两份示例分别运行两次，输出相同。原先 flat_hierarchy 汇总逐字段不变。[扩展验证记录](copper_extra.json)与主实验分开，未把相似的编程器设计算作独立留出项目。

|开发样例|电气焊盘|过孔|填充多边形|原始、局部断连、去平面的最少补连数|
|---|---:|---:|---:|---|
|[pic_programmer](https://github.com/KiCad/kicad-source-mirror/blob/5526fba124bcbb1bdf626614248b5a73aa5b5123/demos/pic_programmer/pic_programmer.kicad_pcb)|240|6|3|0、1、39|
|[StickHub](https://github.com/KiCad/kicad-source-mirror/blob/5526fba124bcbb1bdf626614248b5a73aa5b5123/demos/stickhub/StickHub.kicad_pcb)|273|87|11|0、1、33|

两份板各含 2 个异形焊盘。StickHub 另有 180 段圆弧与 1 个椭圆非镀槽。pic_programmer 同样排除了 19 个铜层文字图元。按下方命令替换为对应板的路径即可复测。

## 复现

在本目录的独立 Python 3.12 环境中执行。将板文件放在版本库外，安装依赖后可通过 `analyze(path)` 或命令行调用。

```sh
python -m pip install shapely==2.1.2 numpy==2.2.6 sexpdata==1.0.2 pytest
curl --fail --location https://raw.githubusercontent.com/KiCad/kicad-source-mirror/5526fba124bcbb1bdf626614248b5a73aa5b5123/demos/flat_hierarchy/flat_hierarchy.kicad_pcb -o /path/to/flat_hierarchy.kicad_pcb
python copper.py /path/to/flat_hierarchy.kicad_pcb
python -m pytest -q test_copper09.py
```

9 个合成测试分别检查填充接触和过孔、拒绝未填充轮廓、带孔区域、异网与跨层接触、孤岛及辐条、旋转和钻孔、异形焊盘支持边界、圆弧方向及非镀槽。缺少可选几何依赖时，测试会跳过。
