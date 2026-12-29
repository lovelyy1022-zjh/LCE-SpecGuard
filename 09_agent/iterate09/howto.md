# 复算与使用

从仓库根目录运行。建议 Python 3.11 及以上。公开分数复算只需标准库。完整求解沿用 EAGLE 几何和电气模块依赖，读取 XLSX 时只解析经过检查的单页 XML 单元格。请使用新输出路径，所有自动编辑只作用于隔离副本。

## 离线核查

```powershell
python -B -X utf8 09_agent/iterate09/iterate_recount.py
python -B -X utf8 scripts/view_iterate09.py artifacts/PCB-Iterate09.html
python -B -X utf8 -m pytest -q -p no:cacheprovider 09_agent/iterate09
```

复算会检查 288 个唯一编号、分类与注入配额、各组局部命中、候选一致性和整板放行。网页支持按工程、多页、三故障、隐式电源脚、同步错值、误放或误拒筛选，目标卡片始终显示全部主测成绩。点开副本可查看实际改动与定位的差异。条件重叠时请关注每行分母。

## 复现 12 板盲测

```powershell
$src = 'artifacts/iterate09-repro/sources'
$out = 'artifacts/iterate09-repro/main'
python -B 09_agent/iterate09/sources/fresh_iterate.py $src --fetch
python -B 09_agent/iterate09/sources/fresh_iterate.py $src
python -B 09_agent/iterate09/iterate_batch.py freeze $out --sources $src
python -B 09_agent/iterate09/iterate_batch.py solve $out
python -B 09_agent/iterate09/iterate_batch.py verify $out
python -B 09_agent/iterate09/iterate_batch.py grade $out
python -B 09_agent/iterate09/iterate_recount.py "$out/report.json"
```

[来源核验](sources/README.md)通过 curl 读取 GitHub 固定提交。原始设计及制造资料由各自上游保留。冻结后请保持版本、依赖、资料不变。求解和评分进程分开，评分前后分别复查所有输入、判决、阶段文件、预览和通过件。进程中断时保留未完成目录，另选新工作目录重新冻结。这里用目录和摘要隔离，没有操作系统级权限分隔。不得将未完成的案例从分母中丢弃。

## 核验自己的离线副本

按[输入绑定格式](../staged09/howto.md)准备 `input/board.sch`、`input/board.brd`、BOM 和版本绑定文件。绑定由可信导出流程提供，核对源文件时需区分待审版本和装配版本。只有文件哈希无法建立两者的业务对应关系。贴片表可按面省略。

```powershell
python -B 09_agent/iterate09/iterate_repair.py input assembly.txt review-copy binding.json --front top.txt --back bottom.txt
```

此入口只输出 C。查看 `review-copy/C/audit.json` 的 `final.rows` 逐件依据、`journal` 阶段与回滚、`reasons` 拦截原因。只使用 `C/accepted` 作为通过试验检查的候选。其余路径含未验候选或被拒尝试。人工复查网络、器件规格、仿真属性、覆铜、DRC 和实际制造版本后再决定是否采用。该入口没有连接编辑器或自动提交生产数据。实际原生工程验收见[单独记录](../iterate_native09/README.md)。

## 历史 GPT 二审与换序

需要已有私有档案和已核对的请求标记。使用该项目的本机凭据配置，禁止将密钥、模型回执或原始请求放入版本库。以下命令只校验本地记录。

```powershell
python -B 09_agent/arbscan09/resume_history.py artifacts/independent09/main artifacts/arbscan09 --cap 0
python -B 09_agent/staged09/paired_gpt.py artifacts/independent09/main artifacts/staged09/orders --cap 0
python -B 09_agent/advance09/factor_orders.py artifacts/independent09/main artifacts/staged09/orders artifacts/advance09/factor --cap 0
```

第一条保留 36 份原协议，按服务商回执核对后才能续跑。恢复额度后先改成 `--cap 1`，确认成功并校核账单再设剩余上限。第二条仅初始化既有双序协议。第三条与第二条共用原顺序及联合变序回执，另增仅换器件行、仅换分类编码两种组合，总计最多 144 个不同请求。换序使用同一器件投影，逐位号解码后比较，仅两边都有效才计入稳定率。费用分别去重，遇到未对账标记先停下，不自动重发。模型复审的费用和结果与本机规则盲测分开报告。
