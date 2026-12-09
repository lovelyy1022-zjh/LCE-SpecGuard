# LCE-FabVerify

> 嘉立创EDA 制造几何反向提取与生产包全等价核验引擎
>
> `#嘉立创EDA AI生态热身赛` · `#LCE-FabVerify` · 嘉立创EDA专业版 (lceda-pro) CLI + Source API 工程化实践

本仓库记录以 AI Agent 驱动**嘉立创EDA专业版**完成电路设计全流程的工程化实践：CLI 环境配置、
Source API 连通性实测、异步等待屏障验证，以及后续的电路设计产出。

---

## 环境基线

| 项 | 值 |
| --- | --- |
| 客户端 | 嘉立创EDA专业版 `D:\lceda-pro\lceda-pro.exe` |
| CLI 版本 | `JLCEDA Pro 4.1.126.e878aa07` |
| Bridge 版本 | `4.1.126.e878aa07`（与 CLI 一致，`versionMatch: true`） |
| 运行模式 | `HALF_OFFLINE`（半离线，本地 `.eprj3` 落盘可用） |
| 工程根 | `%USERPROFILE%\Documents\LCEDA-Pro\projects\` |
| Skill | `easyeda-cli`，源 `github.com/easyeda/easyeda-cli-skill` |
| 工具链 | Python 3.12.4 / Git 2.56.1 / Windows 11 |

---

## 三条工程红线

本项目所有操作严格遵守以下红线，任何提交都不得违反：

1. **严禁直接读写 `.eprj3` 文件。**
   `.eprj3` 是双向同步的文件夹工程：编辑器保存立刻写盘，磁盘改动会被自动重载。
   并发读写会导致**工程损坏**。一切工程修改必须通过 `lceda-pro invoke` 调用 Source API 完成。

2. **严禁用固定 `sleep` 替代等待屏障。**
   Source 写入后约 1 秒网表与 DRC 才异步刷新。必须调用官方屏障：
   - `SCH_SourceDocument.waitForPersistReady` —— 等磁盘落盘（关工程 / 换会话 / 交付 / 被其它进程读取）
   - `SCH_Document.waitForAllDocsConsistent` —— 等画布与读模型重建（读网表 / DRC / 区域查询 / 飞线）

   两者是**独立链路**，按后续操作依赖哪一侧择一或先后调用。

3. **引脚坐标必须用 `SCH_SourcePin.getGeometry()` 读取，严禁自行推算。**
   该接口返回全部引脚的 `side` / `length` / `direction` / `bodyBBox`（已应用旋转与镜像），
   自行推算会踩相邻引脚几何碰撞。

---

## 目录结构

```text
.
├── README.md                    本文件
├── .gitignore                   忽略规则（排除缓存与密钥，保留工程结构）
├── scripts/
│   └── smoke_test.py            CLI + Source API 冒烟测试
├── tests/
│   └── sandbox_demo/            空白测试工程结构副本（只读存档，非活工程）
├── 方案_555呼吸灯板.md           前序设计：555 呼吸灯板方案
├── 设计说明_555呼吸灯板.md       前序设计：设计说明
└── 输出/                        前序设计：产出文件
```

---

## 快速开始

```powershell
# 1. 确认客户端已在运行（必须人工启动，Agent 不得自行拉起）
& 'D:\lceda-pro\lceda-pro.exe' doctor

# 2. 运行冒烟测试
cd D:\AI\PCB
python scripts/smoke_test.py

# 3. 保留会话以便人工观察
python scripts/smoke_test.py --keep-session
```

冒烟测试会依次验证：`doctor` 桥接连通 → `open` 取得 session id → `invoke` 执行最小 Source
写入（带网络名的导线）→ 显式调用两个异步等待屏障并计时 → 回读画布校验 → `session close --destroy`。

日志输出到 `logs/smoke_test.log`。

---

## 目标验收表

> 占位章节，随赛事推进逐项填写。

| 编号 | 验收项 | 判定标准 | 状态 | 证据 |
| --- | --- | --- | --- | --- |
| A-01 | CLI 环境配置 | `doctor` 返回 `connected: true` 且 `versionMatch: true` | ✅ 通过 | `logs/smoke_test.log` 步骤 1 |
| A-02 | Source API 连通性 | `invoke` 信封顶层 `ok: true`，Source 方法自身 `ok: true` | ✅ 通过 | 步骤 4，导线组 `primitiveId` 已返回 |
| A-03 | 落盘等待屏障 | `waitForPersistReady` 返回 `ok: true`，`pendingDocs` 为空 | ✅ 通过 | 实测 363 ms，`waitedMs=360` |
| A-04 | 画布一致性屏障 | `waitForAllDocsConsistent` 返回 `ok: true` 且 `timeout: false` | ✅ 通过 | 实测 396 ms |
| A-05 | 写入对读模型可见 | 屏障后画布回读到本次写入的网络名 | ✅ 通过 | 回读 `SMOKE_TEST_100803` |
| A-06 | 仓库规范 | `.gitignore` 排除缓存密钥、保留工程结构 | ✅ 通过 | 见 `.gitignore` |
| A-07 | 电路设计产出 | 〔待填〕 | ⬜ 未开始 | 〔待填〕 |

---

## 参考

- 官方 Skill 仓库：<https://github.com/easyeda/easyeda-cli-skill>
- 嘉立创EDA专业版：<https://lceda.cn>
