# 使用与复算

在开发分支根目录执行。复现全流程请先安装项目依赖并按 [ngspice 说明](../inverse09/spice.md)配置。查看公开结果只需 Python 标准库。

## 离线报告

```powershell
$d = "09_agent/nominal09"
python -B -X utf8 "$d/recount_nominal.py"
python -B -X utf8 "$d/view_nominal.py" nominal-review.html
```

页面支持工程、故障、换序异议、误修、误拒、未核定器件等筛选。重新计算每个分组的指标。复算器会核验注入配额、实际送审、放行、证据计数及换序差异。要重做文件级等价验证还需要本机原件和回执。

## 单板检查与真实供料

仅处理副本。输入目录中提供 EAGLE XML 的 board.sch、board.brd。每次运行给出不同的新目录，不能与输入或证据目录重叠。

```powershell
python -B -X utf8 "$d/audit_nominal.py" damaged manual-check
python -B -X utf8 "$d/audit_nominal.py" damaged manual-with-local --mode local
python -B -X utf8 "$d/audit_nominal.py" lemming-copy manual-order --board Lemming_SMD --procurement vendor/wsn_hardware
```

默认不发推理请求。仅已达到送审条件的预览才进行二审。`local` 要求本机 11439 端口固定版本的 Qwen3 4B，`gpt` 允许将两份等价但顺序不同的电路投影发给项目既定 GPT 接口并收费。两种投影都可能包含设计位号、标称、器件型号和网络连接。需先确认数据可外发，凭证只从进程环境变量 `LCE_GPT_API_KEY` 读取。回执不完整时先查发送状态，不要反复执行。

`manual.json` 的 before、after、unchanged 给出两次扫描及未修改支路，needsReview 列出缺乏明确标称证据的器件。audit 分列两次逐项判断，wholeBoardRelease 固定为 false。purchasing 是独立采购修复副本，transaction/upgraded 是后续整板预览。任何交付生产前都应人工核对标称、未修改支路和编辑器检查。采购模式仅支持[登记的项目与修订](procure/README.md)，其他设计应独立接入对应资料。

## 复现主盲测

固定本机模型摘要和参数见 [exclusive_vote.py](exclusive_vote.py)。重跑历史工程不增加独立留出数量。下列主测命令只调用本地推理服务，取回工程时才访问公开来源。

```powershell
$w = "artifacts/reproduce-nominal"
$r = "$w/main"
python -B -X utf8 "$d/fresh_nominal.py" "$w/sources" --fetch
python -B -X utf8 "$d/nominal_inputs.py" "$w/sources" $r
foreach ($phase in @("lock","prepare","review","finish","grade")) {
    python -B -X utf8 "$d/nominal_flow.py" $phase $r
    if ($LASTEXITCODE -ne 0) { throw $phase }
}
```

进入 grade 以前必须已有全组判决封存。补测两个随板 BOM 的独立流程见 [assembly.md](assembly.md)。[供料验证](procure/README.md) 和 [厂家目录](catalogue/README.md) 另行复算。后续选板应合并本次候选清单、供料项目与曾接触的其他仓库，继续核查同一硬件的不同来源。

## 历史回放与 GPT 恢复

本机历史配对实验使用 [独立复检组](../independent09/README.md) 的 36 个原始投影。先用 `compact_review.archive` 核实旧封存，再用 `exclusive_vote.collect(records,folder,True)` 生成两份本机回复。folder 应为工作目录的 old-paired 子目录。随后用以下命令按冻结的送审件和已有评分记录核对。公开结果采用独占创建，不覆盖已发布文件。

```powershell
python -B -X utf8 "$d/replay_nominal.py" artifacts/independent09/main artifacts/nominal09
python -B -X utf8 09_agent/arbscan09/resume_history.py artifacts/independent09/main artifacts/arbscan09
```

第二条默认只读。确认额度恢复后使用[原样恢复流程](../arbscan09/howto.md)，先按一条上限试发，取得回执后按实际剩余数量执行。原请求保持旧的模型、提示和输出协议，不将本机换序试验冒充原始 GPT 补测。本轮已明确拒绝的单条尝试单独保留，未确认的其他请求不允许自动重试。

## 补充诊断

在上述主组和独立随板清单实验都已封存、清单补测输出目录是 $w/bom-supplement 时，运行以下命令复查先后顺序。入口验证本轮清单、标称规则和局部编辑的封存记录。该流程为已解封数据的开发回放，发布目录采用独占创建或已有相同内容校验。

```powershell
python -B -X utf8 "$d/recheck_bom.py" $r "$w/sources" "$w/bom-supplement" "$w/post-bom"
```
