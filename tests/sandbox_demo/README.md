# tests/sandbox_demo — 冒烟测试工程

本目录是 `scripts/smoke_test.py` 所用空白测试工程的**结构副本**，用于让仓库自带一份可复现的
`.eprj3` 工程结构与源码，便于评审核对。

## 重要：这不是"活工程"

嘉立创EDA专业版的 `.eprj3` 是**双向同步**的文件夹工程：编辑器保存会立刻写盘，磁盘改动也会被编辑器
自动重载。**并发读写会损坏工程**。

因此本仓库遵守以下红线：

- **严禁直接读写本目录或客户端工程目录中的 `.eprj3` / `.esch2` / `.epcb2` / `.epan2` 文件**
- 一切工程修改必须通过 `lceda-pro invoke` 调用 Source API 完成
- 本目录仅在冒烟测试跑完后**单向复制**更新，只作存档与评审用途

## 活工程位置

编辑器真正同步的工程在客户端工程根目录下：

```text
%USERPROFILE%\Documents\LCEDA-Pro\projects\sandbox_demo\
```

## 目录结构

```text
sandbox_demo.eprj3            工程清单
eprj3-intro.md                工程说明 (客户端生成)
sch/Schematic1/P1.esch2       原理图 Schematic1 / 图页 P1
sch/Schematic2/P1.esch2       原理图 Schematic2 / 图页 P1 (冒烟测试写入目标)
sch/*/Schematic*.ecfg         原理图配置
pcb/PCB1.epcb2                PCB 文档
panel/Panel1.epan2            面板文档
```

## 冒烟测试写入的内容

`scripts/smoke_test.py` 每次运行会向 `Schematic2/P1` 写入一条带网络名的导线，
网络名格式为 `SMOKE_TEST_<时分秒>`，用于验证 Source API 写入与异步等待屏障。
