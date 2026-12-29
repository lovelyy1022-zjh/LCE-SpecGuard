# 严格无模板补充样本

本轮独立留出与课程专项均为 **0 项**。仅使用两个来自上一轮初筛、未入组且未用于模型开发的工程副本作开发验证。每个工程各有一个满足既有 `fresh_single.classes(doc)[ref]["templateFree"]` 的可注入位点，并且对应原生 CAM 装配清单提供了可读的标称值。来源筛选没有读取模型判断、修复结果或得分。

[来源记录](sources.json)固定双图、装配 BOM、贴片表的提交和 SHA-256。开发验证的独立性按主组筛查前的历史排除记录核对，另排主组选中所有者、布局和连线。使用相同条件分析其他候选时，同课编号和归一化设计名都命中历史记录的项目被排除。该项目的原始正面贴片表还在解析时因中心坐标重合被拒绝。记录中的 `excluded.placement` 只用于追溯，不参与验证，也不计作有效坐标表。

从仓库根目录执行以下命令复核已保存的副本。

```powershell
python 09_agent/staged_extra09/extra_sources.py artifacts/staged_extra09/sources
```

程序的默认组 `fresh` 和 `course` 都返回空列表。开发核验需要显式使用 `projects("development")` 及 `read_pairs(folder,"development")`，再按对应行调用 `read_assembly(folder,row)` 和 `read_placements(folder,row)`。不要通过目录遍历挑选样本。
