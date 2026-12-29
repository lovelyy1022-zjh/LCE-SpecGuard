# 使用与复算

从开发分支的仓库根目录运行。建议使用 Python 3.11 或更新版本。报告复算仅需标准库。完整评测沿用历史 EAGLE 解析与几何依赖，装配模块另支持 openpyxl。所有输出目录应是新路径。命令不会向编辑器或云工程写入。

## 快速复核

```powershell
python -B -X utf8 09_agent/staged09/stage_recount.py
python -B -X utf8 scripts/view_staged09.py artifacts/PCB-Staged09.html
python -B -X utf8 -m pytest -q -p no:cacheprovider 09_agent/staged09
```

第一条重算三组分数并检查逐例一致性。第二条生成离线网页，可切换项目、三故障、严格无模板、拦截原因等条件。第三条默认跳过需要旧工程副本的回归用例，详见[重建说明](rebuild/README.md)。

## 从原始制造资料重跑

```powershell
$src = 'artifacts/staged09-repro/sources'
$work = 'artifacts/staged09-repro/main'
python -B 09_agent/staged09/sources/fetch_archive.py $src
python -B 09_agent/staged09/sources/fresh_staged.py $src
python -B 09_agent/staged09/staged_batch.py freeze $work --sources $src
python -B 09_agent/staged09/staged_batch.py solve $work
python -B 09_agent/staged09/staged_batch.py verify $work
python -B 09_agent/staged09/staged_batch.py grade $work
python -B 09_agent/staged09/stage_recount.py "$work/report.json"
```

第一步通过 curl 从固定的 GitHub 提交归档获取研究副本，核对压缩包提交号及逐文件摘要。网络中断可用同一目录续取。主组封存后请勿修改规则或研究资料。求解中断保留现场，复现实验请使用新的工作目录。为避免错把未完成任务算入结果，评分必须找到所有副本的验收记录并通过二次核验。归档分区和代码路径实现评测隔离，操作系统没有另设权限隔离。

## 审查一份自己的 EAGLE 副本

将原理图和 PCB 副本分别命名为 `board.sch`、`board.brd`，放在单独的输入目录。使用经过版本核对的[生产清单和贴片表](production/README.md)。通过可信项目管理记录提供绑定文件，字段如下。摘要为各原始文件的 64 位十六进制 SHA-256，`files` 指待审副本。没有贴片表时省略相应的面和命令行选项。

```json
{
  "revision": "release-id",
  "files": {"sch": "schematic-digest", "brd": "pcb-digest"},
  "assembly": "bom-digest",
  "placements": {"front": "top-file-digest", "back": "bottom-file-digest"}
}
```

```powershell
python -B 09_agent/staged09/staged_repair.py input assembly.txt review-copy binding.json --front top.txt --back bottom.txt
```

入口检查版本字段非空和输入摘要是否与绑定文件一致。绑定文件必须由使用者或可信导出流程确认所属版本，随意把当前文件一起算摘要无法验证版本对应关系。输出 `audit.json` 的 `final.rows` 逐件记录，`journal` 保存阶段验收。失败尝试可留存，只有 `kept` 为真的步骤进入下一阶段。`preview` 是局部修改，`accepted` 也是离线试验副本。无有效装配证据的单域缺失、非 R/C 的电气参数和生产可制造性仍需人工检查。

## 恢复历史 GPT 审查

两条链路使用同一份原始投影。凭据由本机项目环境提供，不写入库。第一条沿用封存请求的原协议，第二条用新的逐器件互斥协议，将器件行和分类编码联合随机错排，按位号解码比较。两条链路的费用及结果分开记账。默认均不发出付费请求。

```powershell
python -B 09_agent/arbscan09/resume_history.py artifacts/independent09/main artifacts/arbscan09 --cap 0
python -B 09_agent/staged09/paired_gpt.py artifacts/independent09/main artifacts/staged09/orders --cap 0
```

需要原有的私有历史档案和已核对的拒绝记录。恢复额度后，第一条先设 `--cap 1`，确认成功回执后再按实际剩余数发送。换序批次最多新增 72 次，按 `--cap` 显式授权调用数。保留请求标记和私有回执。任何未确认的请求先对账，不以缺失回复推断没有扣费，也不自动重发。用量按原有代码费率统计，实际扣款以平台账单为准。
