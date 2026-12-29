# 复算与使用

从仓库根目录运行。建议 Python 3.11 及以上。公开分数复算只需标准库。完整求解沿用 EAGLE 几何和电气模块依赖，读取 XLSX 需 openpyxl。请使用新输出路径，所有自动编辑只作用于隔离副本。

## 离线核查

```powershell
python -B -X utf8 09_agent/advance09/advance_recount.py
python -B -X utf8 scripts/view_advance09.py artifacts/PCB-Advance09.html
python -B -X utf8 -m pytest -q -p no:cacheprovider 09_agent/advance09
```

复算会检查 288 个唯一编号、分类与注入配额、各组局部命中、候选一致性和整板放行。网页支持按工程、多页、三故障、同步错值、误放或误拒筛选。点开副本可查看实际改动与定位的差异。条件重叠时请关注每行分母。

## 复现 12 板盲测

```powershell
$src = 'artifacts/advance09-repro/sources'
$out = 'artifacts/advance09-repro/main'
python -B 09_agent/advance09/sources/fresh_advance.py $src --fetch
python -B 09_agent/advance09/sources/fresh_advance.py $src
python -B 09_agent/advance09/advance_batch.py freeze $out --sources $src
python -B 09_agent/advance09/advance_batch.py solve $out
python -B 09_agent/advance09/advance_batch.py verify $out
python -B 09_agent/advance09/advance_batch.py grade $out
python -B 09_agent/advance09/advance_recount.py "$out/report.json"
```

[来源核验](sources/README.md)通过 curl 读取 GitHub 固定提交。原始设计及制造资料由各自上游保留。冻结后请保持版本、依赖、资料不变。求解和评分进程分开，评分前后分别复查所有输入、判决、阶段文件、预览和通过件。进程中断时保留未完成目录，另选新工作目录重新冻结。这里用目录和摘要隔离，没有操作系统级权限分隔。不得将未完成的案例从分母中丢弃。

## 核验自己的离线副本

按[前一版的输入绑定格式](../staged09/howto.md)准备 `input/board.sch`、`input/board.brd`、BOM 和版本绑定文件。绑定由可信导出流程提供，核对源文件时需区分待审版本和装配版本。只有文件哈希无法建立两者的业务对应关系。贴片表可按面省略。

```powershell
python -B 09_agent/advance09/advance_repair.py input assembly.txt review-copy binding.json --front top.txt --back bottom.txt
```

此入口只输出 C。查看 `review-copy/C/audit.json` 的 `final.rows` 逐件依据、`journal` 阶段与回滚、`reasons` 拦截原因。只使用 `C/accepted` 作为通过试验检查的候选。其余路径含未验候选或被拒尝试。人工复查网络、器件规格、仿真属性、覆铜、DRC 和实际制造版本后再决定是否采用。该入口没有连接编辑器或自动提交生产数据。

## 历史 GPT 二审与换序

需要已有私有档案和已核对的请求标记。使用该项目的本机凭据配置，禁止将密钥、模型回执或原始请求放入版本库。以下命令只校验本地记录。

```powershell
python -B 09_agent/arbscan09/resume_history.py artifacts/independent09/main artifacts/arbscan09 --cap 0
python -B 09_agent/staged09/paired_gpt.py artifacts/independent09/main artifacts/staged09/orders --cap 0
python -B 09_agent/advance09/factor_orders.py artifacts/independent09/main artifacts/staged09/orders artifacts/advance09/factor --cap 0
```

第一条保留 36 份原协议，按服务商回执核对后才能续跑。恢复额度后先改成 `--cap 1`，确认成功并校核账单再设剩余上限。第二条仅初始化既有双序协议。第三条与第二条共用原顺序及联合变序回执，另增仅换器件行、仅换分类编码两种组合，总计最多 144 个不同请求。换序使用同一器件投影，逐位号解码后比较，仅两边都有效才计入稳定率。费用分别去重，遇到未对账标记先停下，不自动重发。模型复审的费用和结果与本机规则盲测分开报告。

## 严格无模板开发参照

[资料索引](sources/supplement.json)的三套小板在上一轮只做过预筛，独立于本轮主组。沿用前轮 `strict_trials.variants`。每块板保留一份原样对照，逐个移除所有严格无模板的 R/C。至少有三个可注入器件时，再叠加另一支路的同步错值和第三支路的焊盘断连。单列结果见[开发记录](supplement.json)。以下命令先取固定提交归档，再核对 SHA-256 后写出九份源文件。目标路径须为空。

```powershell
@'
import sys, json, subprocess
from pathlib import Path
sys.path.insert(0, "09_agent/advance09/sources")
import fresh_advance as f
for row in json.loads((f.HERE/"supplement.json").read_bytes())["projects"]:
    f.verify_links(row)
    url = f"https://codeload.github.com/{row['repo']}/zip/{row['commit']}"
    data = subprocess.check_output(["curl", "--disable", "--fail", "--silent", "--show-error",
                                    "--max-filesize", "85000000", "--max-time", "90", "--url", url])
    files = f.members(row, data)
    output = Path("artifacts/advance09-repro/extra")/row["id"]
    output.mkdir(parents=True)
    for name, content in files.items():
        with (output/name).open("xb") as fp:
            fp.write(content)
'@ | python -B -X utf8 -
python -B scripts/strict_advance09.py artifacts/advance09-repro/extra artifacts/advance09-repro/special
python -B scripts/strict_advance09.py artifacts/advance09-repro/extra artifacts/advance09-repro/special --recount
```

## 隐藏文字旋转复核

解封后开发的可选工具。若 C 已恢复隐藏字段、保留坐标待核标记，可用下列命令另存提议。需要至少三个其他器件、两个方向，所有有同类隐藏字段的器件均须符合文字跟随本体的规律。只处理正面直角旋转，强制保留原有拦截，不推断原始文字偏移。

```powershell
python -B scripts/align_advance09.py review-copy text-suggestion input assembly.txt --front top.txt --back bottom.txt
```

该命令重验原审查输入和副本，撤销新角度后须按字节还原预览。输出只有 `manual-preview` 和 `review.json`。若坐标资料不完整或有争议，请人工核对，勿送产。
