# 原始制造清单配对来源

本组包含 12 个此前未参与开发或预筛的 EAGLE 工程，来自 12 个 GitHub 所有者，含 4 个多页原理图设计。所有 12 份清单都来自相应设计的同一上游提交。其中 11 份为 CAMOutputs 下的装配导出，一份位于 manufacturing/assembly，附有同版双面贴片表。[来源清单](sources.json)列出原始链接、版本、路径、SHA-256、布局和连线摘要。原始设计、BOM 和坐标表仅存入忽略目录。

## 入组与限制

1. 继承 `staged_extra09/extra_sources.py` 的累计历史排除和布局记录，按既有作者、仓库、提交、文件摘要、名称与型号族、布局及连线签名排重。本轮登记 553 个尝试过的仓库，占位记录包括下载失败或找不到合适工程的来源。后续从 `fresh_advance.exclusions()` 和 `layouts()` 继续排重。
2. 双图必须同名，并在装配文件名中保留设计标识。比对位号清单与原板。BOM 不得有板上不存在的位号，所有可注入 R/C 位号均须有对应行，已读出的可用标称不得与图纸不符。至少两个位号应具备可匹配的非零值。适配器不确定的值不提供定值证明。项目中同名而无明确修订对应关系的其他文件不进入样本。
3. 优先选择有严格无模板位点、多页设计和可读坐标表的工程，再考虑规模。使用既有注入器、同一随机种子进行唯一性预检。每板 24 个盲号，全组共 288 个，入组未查看任何预测、验收结论或得分。
4. 六个工程有格式可读的贴片表。贴片表按面传递，缺失或格式不合格时返回空映射。读入成功后仍需由运行时独立检查几何一致性。CAM 装配导出记录设计时的装配意图，实物采购和贴装情况未经核验。
5. 本组满足制造资料和样本配额的工程中，最终没有严格 `templateFree` 位点。严格无模板能力须另外验证。其他预筛或开发验证不得并入本组。

## 复取和验证

在仓库根目录沿用主实验的 Python 环境，联网复取需要 curl。首条从固定提交的 GitHub 归档读取所列文件，遇到同名但内容不同的本地文件会停止。

```powershell
python 09_agent/advance09/sources/fresh_advance.py artifacts/advance09/sources --fetch
python 09_agent/advance09/sources/fresh_advance.py artifacts/advance09/sources
python 09_agent/advance09/sources/fresh_advance.py artifacts/advance09/sources --verify-upstream
python -m pytest -q 09_agent/advance09/sources/test_fresh_advance.py
```

离线读入使用 `projects()` 和 `read_pairs(folder)`。生产数据通过 `read_assembly(folder, row)` 原样读取，`read_placements(folder, row)` 按 `front` 和 `back` 返回非空文件。

## 固定来源

| 项目 | 版本 | 原始 BOM | 可注入位号 | 页数 | 贴片表 |
|---|---|---|---:|---:|---:|
| p01 | [NebraLtd/nebra-lora-hardware](https://github.com/NebraLtd/nebra-lora-hardware/tree/7f56b8292b972570a67be161518306fcdbe2fb0e) | [CSV](https://github.com/NebraLtd/nebra-lora-hardware/blob/7f56b8292b972570a67be161518306fcdbe2fb0e/Light-Hotspot-Pi0-SPI/lightMiner_2021-04-16-1337/CAMOutputs/Assembly/BOM_lightMiner.csv) | 36 | 3 | 1 |
| p02 | [Mufta-Akin/StarterElectronicPCB](https://github.com/Mufta-Akin/StarterElectronicPCB/tree/a45bf8f1f991ebe886613402d42154536ab4a44b) | [TXT](https://github.com/Mufta-Akin/StarterElectronicPCB/blob/a45bf8f1f991ebe886613402d42154536ab4a44b/CAMOutputs/Assembly/Starter.txt) | 5 | 2 | 1 |
| p03 | [Draggfive/Air_Quality_IoT](https://github.com/Draggfive/Air_Quality_IoT/tree/16841186706fe211482b5459be833eb68f29a4cc) | [XLSX](https://github.com/Draggfive/Air_Quality_IoT/blob/16841186706fe211482b5459be833eb68f29a4cc/Eagle%20PCB/CAMOutputs_Probe/Assembly/Probe_BOM.xlsx) | 30 | 2 | 1 |
| p04 | [hacker-fab/piezo-nanopositioner](https://github.com/hacker-fab/piezo-nanopositioner/tree/89b86295ccdc60b32238dae5d4c9f5858408c60d) | [CSV](https://github.com/hacker-fab/piezo-nanopositioner/blob/89b86295ccdc60b32238dae5d4c9f5858408c60d/electronics/CAMOutputs/Assembly/Nanopositioner%20BOM%20-%20nanopositioner%20%281%29.csv) | 19 | 2 | 0 |
| p05 | [FarhadGUL06/bp_monitor_device](https://github.com/FarhadGUL06/bp_monitor_device/tree/d90b5bb38464f312d90b30e09f760c57a2338341) | [CSV](https://github.com/FarhadGUL06/bp_monitor_device/blob/d90b5bb38464f312d90b30e09f760c57a2338341/hardware/aux_pcb/manufacturing/assembly/BOM_BP_Monitor_Aux.csv) | 8 | 1 | 2 |
| p06 | [GiacomoAD/SR-NIRS](https://github.com/GiacomoAD/SR-NIRS/tree/115183523e4ab09d05c3ad5b185433e866f5085c) | [TXT](https://github.com/GiacomoAD/SR-NIRS/blob/115183523e4ab09d05c3ad5b185433e866f5085c/EAGLE/CAMOutputs/Assembly/MD_02_SCHM.txt) | 31 | 1 | 2 |
| p07 | [btb/ltobms](https://github.com/btb/ltobms/tree/99e79f11f42f9c18e8d1841fc34b97f216e00c3e) | [TXT](https://github.com/btb/ltobms/blob/99e79f11f42f9c18e8d1841fc34b97f216e00c3e/CAMOutputs/Assembly/discharger.txt) | 48 | 1 | 1 |
| p08 | [Danjorito/Proyecto_Encoder_Optico](https://github.com/Danjorito/Proyecto_Encoder_Optico/tree/19a3e8e9f2062ad75a97f1e7d395b5016843dc62) | [CSV](https://github.com/Danjorito/Proyecto_Encoder_Optico/blob/19a3e8e9f2062ad75a97f1e7d395b5016843dc62/Esquematico%2BBOM/BOM/CAMOutputs/Assembly/BOM_Esquematico_Encoder.csv) | 4 | 1 | 0 |
| p09 | [sdelgadocupm/ISE_2026_XA2](https://github.com/sdelgadocupm/ISE_2026_XA2/tree/1179b5f9ef0fb84194311ade0b02b367ea03125c) | [CSV](https://github.com/sdelgadocupm/ISE_2026_XA2/blob/1179b5f9ef0fb84194311ade0b02b367ea03125c/Analogica/eagle/amp_ins/CAMOutputs/Assembly/amp_ins.csv) | 15 | 1 | 0 |
| p10 | [Backkevin/My_Homematic_Project](https://github.com/Backkevin/My_Homematic_Project/tree/ac3c3bb58ee6805b7e23cea3ea2dfd7e72e6590c) | [TXT](https://github.com/Backkevin/My_Homematic_Project/blob/ac3c3bb58ee6805b7e23cea3ea2dfd7e72e6590c/HM-ES-PMSw1-Pl_GosundSP1/CAMOutputs/CAMOutputs%20V1.2/Assembly/HB-power_v1.2.txt) | 16 | 1 | 0 |
| p11 | [Acliad/CircuitClock](https://github.com/Acliad/CircuitClock/tree/25f08e65307a26f569765a2cece6d1a9d2855700) | [TXT](https://github.com/Acliad/CircuitClock/blob/25f08e65307a26f569765a2cece6d1a9d2855700/CAMOutputs/Assembly/CircuitClockHandLayout.txt) | 64 | 1 | 0 |
| p12 | [Khaiduy/PCB](https://github.com/Khaiduy/PCB/tree/f2a134de849b04a529cccbcf66dc5cd69b01ecbb) | [TXT](https://github.com/Khaiduy/PCB/blob/f2a134de849b04a529cccbcf66dc5cd69b01ecbb/PCB_ROHM_BaAnh/CAMOutputs/Assembly/PCB_ROHM_BaAnh.txt) | 99 | 1 | 0 |
