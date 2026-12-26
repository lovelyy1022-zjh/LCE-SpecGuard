# 原生实际覆铜与接地焊盘失联

嘉立创专业版 4.1.128，复用上轮官方「快速入门」样例，新建两份隔离副本，各取一个不同的 GND 通孔。两个工况来自同一个工程，单列为开发验证。仅在副本新增 150 mil 方形禁止覆铜区，重铺后删除限制并再次重铺。保存、关闭、重开，先读取已存填充，再执行一次重铺。

|状态|主地平面接通的焊盘|热焊线|DRC|
|---|---:|---:|---:|
|初始重铺|20/20|73|1|
|局部禁止覆铜|19/20|69|3|
|撤销后重铺|20/20|73|1|
|重开读取保存填充|20/20|73|1|
|再次重铺|20/20|73|1|

[两份结果](summary.json)均仅命中所选失联焊盘。两次失联时钻孔外缘探测环到填充铜的最近距离分别为 60.100 和 58.415 mil。原生 DRC 都新增两条 No Connection，其中一条定位在被选焊盘。重开前后保留原有一条网表错误、一条 ERC。原始归档哈希、非目标器件、焊盘、走线及原理图复核通过，实验会话关闭。

## 核验方式和适用范围

- [采集脚本](capture_fill.py)从 `pcb_PrimitivePour.rebuildAllCopperRegions()` 和 `pcb_PrimitivePoured.getAll()` 获取实际填充。用所属边界的对象 ID 关联网络，再读取 `getState_PourFills()`、`path.getSourceStrictComplex()`、实体填充标志和线宽。客户端内置离散化在首次调用中返回未实现，保留的原始路径可独立解析。后续脚本直接读取路径。
- [复核脚本](grade_fill.py)针对本样例单个顶层 GND 复合面，解析 L、ARC，扣除孔洞，按线宽并入热焊线。此版本实际填充数组坐标与线宽按每单位 10 mil 换算，核对实测热焊线中心与通孔位置。角度细分 1° 与 0.5° 的连通结论需一致。每个阶段有 36 条封闭路径。areaMM2 记录填充和热焊线合并后扣除地网钻孔的近似面积，未计入所有独立焊盘铜。
- 地网上没有独立走线或过孔。以钻孔外 1 mil 环带与填充的相交面积大于 0.01 平方 mil 作为接触证据，选接通焊盘最多的连通分量。两次断连均先按几何推断再对照原生检查。该方法未覆盖一般多层过孔、金属化工艺、非地网短路、阻抗及电流承载能力。探环到铜面的距离与焊盘外缘间隙口径不同。
- 重开的原生填充和复原后填充均需与初始填充的几何对称差小于 0.0001 平方 mil。拒绝不支持的轮廓编码和缺失的真实填充。

## 复跑

从本目录运行，依赖项目原有 CLI 桥及 Shapely 2.1.2。使用安装目录下的 `resources/app/assets/db/example-projects.zip` 与两个全新私有输出目录。当前 CLI 无其他活跃会话时才运行。复核仅需归档、保存的快照及 Shapely。

```sh
python -B -X utf8 capture_fill.py example-projects.zip first
python -B -X utf8 capture_fill.py example-projects.zip second --second
python -B -X utf8 grade_fill.py example-projects.zip first second
python -B -X utf8 -m pytest -p no:cacheprovider -q test_fill_native.py
```
