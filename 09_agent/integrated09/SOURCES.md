# 厂家规格证据 · 2026-12-17

本页记录本机曾核验的资料和查证位置。仓库不含厂家原件或摘录，缺少原件时公开版会返回待查。

原三板有 13 个电容位置、6 个不同完整料号。已核实 8 个位置、3 个不同料号。另一个三星 6.3 V 料号用于新合成评测，不替换原板元件。每次查询都重算本机原件哈希，三星页面还检查完整包装料号、尺寸、温度特性、容量、公差与额定电压。原始 HTML、PDF 仅在本机 private/ 保存，已单独忽略，不进交付清单。

## 完整料号原页

以下数据位于官网产品页的包装代码列表及 Characteristics 表，依据 Rated Voltage 行。页面未列修订版，记录取得日期、网址及内容摘要。用于项目设计筛查。型号与工程属性冲突或原件失配时保留未知。

|完整料号及原页|条件|额定值|本机文件及 SHA-256|
|---|---|---|---|
|[CL10A106KP8NNNC](https://product.samsungsem.com/mlcc/CL10A106KP8NNN.do)|0603，10 µF ±10%，X5R，−55 至 +85 °C|10 Vdc|samsung.html `9a4aa6e4eed3b1acdcda8d8f6f0baaa1f2b6f76f618ca8dbd5df89f8b714ed15`|
|[CL10A106MQ8NNNC](https://product.samsungsem.com/mlcc/CL10A106MQ8NNN.do)|0603，10 µF ±20%，X5R，−55 至 +85 °C|6.3 Vdc|samsung_low.html `0685c45d75699cb339bb6fc9f32890bbac7f9103544e3c297cd4da2e49b4f06a`|
|[CL10B104KB8NNNC](https://product.samsungsem.com/mlcc/CL10B104KB8NNN.do)|0603，100 nF ±10%，X7R，−55 至 +125 °C|50 Vdc|CL10B104KB8NNN.html `87a4125f7f31c4728ab56ec2008dd2c0b6eca190ea868824a1542b161d20a01b`|
|[CL10B103KB8NNNC](https://product.samsungsem.com/mlcc/CL10B103KB8NNN.do)|0603，10 nF ±10%，X7R，−55 至 +125 °C|50 Vdc|CL10B103KB8NNN.html `a30bdd927886ab9475f853ac65cb5af5ea9c3ff381cd1e5b26095c5decaffdaf`|

## 未取得完整料号原件的三项

- **原缺陷板 C1，0603X106K6R3NT。** [风华高科规格书](https://atta.szlcsc.com/upload/public/pdf/source/20260730/02F3503A6D76391150EDFB346112EFA5.pdf#page=10)有厂家标识。PDF 第 10 页，印刷页 8 的 0603、X5R、10 µF 行同时有 6.3、10、16、25 V 档。PDF 全文无该完整料号，未按料号编码推算。封面版本和日期空白，末页列到 A0005，日期次序异常，不据此认定最新版。fh.pdf `705023d3be0454148a96fc2715d249a32d8ff442e70b64d1116d3490ed1d8136`。[经销商条目](https://item.szlcsc.com/100444.html)标称 6.3 V，低于 5 V × 1.5 = 7.5 V 的项目门槛，建议优先核实。厂家单件页请求返回服务错误。需取得明确列出完整料号及额定值的风华产品页或承认书。当前仍为 family-only，D3 待查。
- **两板的 C2，0603X226M100CT。** [华新科系列承认书](https://atta.szlcsc.com/upload/public/pdf/source/20191217/C469650_84AD5C6F618CF4AC0C6D987F2E8FE6F8.pdf#page=4)为 2016 年 12 月 ASC General Purpose 001AB AS，第 4 页给出系列范围，未找到完整料号。walsin2.pdf `e9efaa02d34ff794dd9cd393bfc59fd3e53be0821e10ea7f8e4e64a151e2630b`。保留 family-only。
- **正常板 C3、C6，0603B104K500NT。** [风华高科型号页](https://www.fhcomp.com/zh-cn/product_info/?prod_code=0603B104K500NT)的搜索索引显示 50 V，但现场获取返回服务错误，无法核对原件哈希。未把索引内容加入规格库，仍记 miss。

上述材料不提供自动换料权限。判定某个位置的工作电压还需核实电容两端及供电条件，不能由 BOM 单独判定。
