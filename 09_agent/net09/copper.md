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

当前支持直线走线、圆钻及矩形、椭圆、圆形和圆角矩形焊盘。遇不支持的走线弧段、异形焊盘、槽钻等会报错。另两个探查文件 pic_programmer 和 StickHub 分别含异形焊盘和弧形走线，未计作有效样本。对圆弧边界使用多边形近似。原板的 19 个铜层文字图元没有入图，几何结果不作为完整 DRC 或生产验收。此工具不推算 EAGLE 轮廓内的实际铺铜。

## 复现

在本目录的独立 Python 3.12 环境中执行。将板文件放在版本库外，安装依赖后可通过 `analyze(path)` 或命令行调用。

```sh
python -m pip install shapely==2.1.2 numpy==2.2.6 sexpdata==1.0.2 pytest
curl --fail --location https://raw.githubusercontent.com/KiCad/kicad-source-mirror/5526fba124bcbb1bdf626614248b5a73aa5b5123/demos/flat_hierarchy/flat_hierarchy.kicad_pcb -o /path/to/flat_hierarchy.kicad_pcb
python copper.py /path/to/flat_hierarchy.kicad_pcb
python -m pytest -q test_copper09.py
```

6 个合成测试分别检查填充接触和过孔、拒绝未填充轮廓、带孔区域、异网与跨层接触、孤岛及辐条、旋转和钻孔。缺少可选几何依赖时，测试会跳过。
