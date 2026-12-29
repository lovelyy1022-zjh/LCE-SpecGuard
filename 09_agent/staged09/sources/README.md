# 原生 CAM 装配来源

本轮选取 12 个不同 GitHub 所有者的 EAGLE XML 工程。每个固定提交都含成对的原理图和 PCB、上游已有的 `CAMOutputs/Assembly/<设计名>.txt` 定宽装配 BOM，以及同目录同设计名的非空贴片坐标表。9 个工程提供单面有效记录，3 个提供双面有效记录。坐标表共 15 份。材料来自真实设计的制造文件，不能确认实物贴装或采购履历。

[来源清单](sources.json)记录每个工程的固定提交、原始文件名、链接、SHA-256 和布局、连线摘要。工程双图和制造文件原文只保存在忽略目录。BOM 和坐标表常与双图由同一软件导出，不能当作两次独立测量。

## 排重与入组

- 沿用 `nominal09/fresh_nominal.exclusions()` 的历次候选排除记录，纳入上轮 `procure` 的项目、文件及布局，核对 201 份历史布局和连线签名。另记录本轮尝试的 308 个仓库及其发现的 EAGLE 双图文件摘要，以供后续排重。未取得工程文件的候选也保留仓库级排除。
- 按所有者、仓库、提交、文件摘要、工程名、型号族、布局及连线排重。同一仓库只取一板。保留有 4 至 40 个符合既有注入条件的 R/C 位号的工程，核对 BOM 位号和原始双图，并检查非空 PnP 中的位号与封装。至少 3 个可注入位号应有可读的非零标称，未从完好图合成 BOM。个别目录同时提供文本和 CSV 坐标，优先同名文本版，避免重复计算。
- 在满足上述约束的工程中选取便于离线复验的板，未依赖模型输出或修复得分。来源选择偏向可解析的装配包，不能估计任意公开工程自带可用清单的比例。装配文件本身可能存在标注或几何差异，运行时仍需逐件核对。
- 采用既有 `single_inputs.variants` 及相同随机种子进行重复性预检。每板生成 24 个唯一盲号，合计 288 个，未读取受测系统的预测或评分。

## 复取与审计

在开发仓库根目录沿用主实验 Python 环境，并确保可用 curl。

```powershell
python 09_agent/staged09/sources/fetch_archive.py artifacts/staged09/sources
python 09_agent/staged09/sources/fresh_staged.py artifacts/staged09/sources
python 09_agent/staged09/sources/fetch_archive.py artifacts/staged09/sources --verify-only
python -m pytest -q 09_agent/staged09/sources/test_fresh_staged.py
```

第一条命令从同一提交的 GitHub 归档提取清单指定文件。只创建不存在的文件，遇到已有文件不符时停止。第二条离线重读并检查布局、内容摘要和来源。第三条仅以重新下载的归档校验既有副本，本次所有 51 个原件均一致。

`projects()` 返回工程元数据，`read_pairs(folder)` 只给双图。`read_assembly(folder,row)` 保留上游文本字节，`read_placements(folder,row)` 用 `front` 和 `back` 分面返回原件。仅需位号的调用方可用 `read_placement(folder,row)`，拼接后会丢失板面信息。

## 固定提交

| 工程 | 上游提交 | 可注入位号数 | 非空坐标表 |
| --- | --- | ---: | ---: |
| p01 | [bradford-hamilton/micronucleus-usb-dev-stick](https://github.com/bradford-hamilton/micronucleus-usb-dev-stick/tree/e0e4f45eb2b48f0b235d2971d8ebd15f59855caf) | 4 | 1 |
| p02 | [HIRO-group/RoboSkin_Circuit_Schematics](https://github.com/HIRO-group/RoboSkin_Circuit_Schematics/tree/b0bf78c6f6c2905ba987be3962311bf8280128c2) | 5 | 1 |
| p03 | [biowaffeln/Creative-Making-Assignments](https://github.com/biowaffeln/Creative-Making-Assignments/tree/f9b6b5d76a0b933a442b4a53e48d96f99a76cb98) | 5 | 1 |
| p04 | [HimaSava/SSD1963-Dev-Board](https://github.com/HimaSava/SSD1963-Dev-Board/tree/bc997f260470f1c64d3e6b2ebaca9d4fba63c172) | 8 | 1 |
| p05 | [calmantara/eagle-wroom](https://github.com/calmantara/eagle-wroom/tree/31e8ae820689d8ca961aba6100ae59304c19ac19) | 12 | 1 |
| p06 | [a5ifshaik/RoboControl-V1](https://github.com/a5ifshaik/RoboControl-V1/tree/6e54bc6ae124a96bc2f3b2de7d5c359c9623eaa7) | 17 | 1 |
| p07 | [JiannnH/MTL_BaroTactile](https://github.com/JiannnH/MTL_BaroTactile/tree/82d62458f66a17311fc769e8d027aa2fda1944b7) | 27 | 1 |
| p08 | [TREC-LAB/sensor-interface-shield](https://github.com/TREC-LAB/sensor-interface-shield/tree/0bba293b7167699d391d960258d3ff9300fcd3b1) | 27 | 2 |
| p09 | [cmattatall/adcs_hardware](https://github.com/cmattatall/adcs_hardware/tree/ebc49a37e4bd0d6720b0a2fca9d68b863aa57830) | 28 | 1 |
| p10 | [timblakely/Pino](https://github.com/timblakely/Pino/tree/566ebc70a19358bbdd58c627c8c4362d8e3cfd55) | 29 | 1 |
| p11 | [varunmarolia/Vaayu](https://github.com/varunmarolia/Vaayu/tree/e328f7f0f58a82e5f49972163ea97dcc21a4f7fb) | 33 | 2 |
| p12 | [Darkextratoasty/flipper-zero-modules](https://github.com/Darkextratoasty/flipper-zero-modules/tree/400d461f5f6847f660fd5cd48a8d42d3457ec22b) | 4 | 2 |
