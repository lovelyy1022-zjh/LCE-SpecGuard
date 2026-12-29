# 使用与复算

以下命令在开发分支根目录执行。安装项目依赖并按 [ngspice 说明](../inverse09/spice.md) 配置本地环境。离线核查公开成绩只需 Python 标准库。

## 离线查看

```powershell
$d = "09_agent/independent09"
python -B -X utf8 "$d/recount_trial.py" "$d/report.json"
python -B -X utf8 "$d/view_trial.py" "$d/report.json" audit-independent.html
```

页面可按项目、故障、位号、误修及新增误拒筛选，还可切换复检组。出于防止覆盖的考虑，输出需要使用未占用的文件名。独立复算器核查注入配额、去重位点、放行资格、逐案命中、请求归属和费用。公开记录不含原图或模型原始答复，双图与收据需从本机封存目录复核。

## 检查新的工程副本

目录含 `board.sch` 和 `board.brd`，输入为 EAGLE XML。以下操作不发模型请求。无模型时缺少遮值推理与修后二审，输出均为人工复核材料。

```powershell
python -B -X utf8 "$d/view_board.py" damaged
python -B -X utf8 "$d/view_board.py" damaged --preview review-new
```

`manual.json` 中可分别查看正式报警、建议、修前和修后扫描、待确认几何与局部动作。`selected` 是完整预览，`local` 是可单独保留的修改。输出目录必须新建且位于原件之外。对未经验证的标称、装配状态和几何，先查设计资料，再在编辑器里复铺铜、检查间距和连通。

## 已登记的装配与采购资料

[供料专项](supply/README.md)提供清单、复取命令和固定 SHA-256。先按其中的 fetch 命令获取公开证据。对相同修订的副本，按实际来源选择一行。额外的 `procurement` 副本保存通过逆验的供料修改。后续扫描从该副本重新开始，不直接批准整板。

```powershell
python -B -X utf8 "$d/view_board.py" filament-copy --board filament --evidence artifacts/supply-replay/drspangle --preview review-filament
python -B -X utf8 "$d/view_board.py" sensor-copy --board sensor_interface --evidence artifacts/supply-replay/PolySync --preview review-sensor
python -B -X utf8 "$d/view_board.py" gateway-copy --board gateway --evidence artifacts/supply-replay/PolySync --preview review-gateway
```

本版只允许已登记的项目、装配版本和厂家料号。未知项目需先增加独立来源的固定清单及对应格式适配，不能用当前电路的标称生成佐证。嘉立创原生副本走[独立实机入口](native/README.md)。

## 主测复现

使用新建目录。复取的同一批工程以后只用于开发回放。前两阶段会检查双图与来源、创建盲号和密封答案。锁定算法后才生成候选，最后全部裁决封存后方可评分。

```powershell
$w = "artifacts/reproduce-independent"
$r = "$w/run1"
python -B -X utf8 "$d/fresh_independent.py" "$w/sources" --fetch
python -B -X utf8 "$d/trial_inputs.py" "$w/sources" $r
python -B -X utf8 "$d/trial_flow.py" lock $r
python -B -X utf8 "$d/trial_flow.py" mask $r
```

下段的遮值命令会向模型发送脱敏电路投影并产生费用。进程内配置 `LCE_GPT_API_KEY`，仅在核对 pending 数和预算后执行。不要把凭据写入版本库。模型再次推理的输出有随机性。共享阶段内完全相同的请求，重启前检查是否存在仅有发送标记的中断请求，不能把未确认请求直接重发。

```powershell
$pending = Read-Host "输入遮值 pending 数"
python -B -X utf8 "$d/trial_flow.py" mask $r --cap $pending
python -B -X utf8 "$d/trial_flow.py" prepare $r
python -B -X utf8 "$d/trial_flow.py" review $r
```

### 本次实际采用的混合复审

GPT 修后请求未取得有效输出，服务端返回密钥支出限额错误。追加的本机盲审在判分前冻结，主测三种算法收到相同候选对应的同一份复审结果。按下列步骤在全新的复现目录执行。无须先触发支出上限或发送 GPT 审核请求。本机需提前安装与脚本摘要匹配的 Qwen3 4B 并在本机回环端口 11439 开启 Ollama。脚本核对模型摘要，只将原有系统说明、盲审问题和答复结构传给本机模型。禁止混用两种复审的回执。

```powershell
python -B -X utf8 "$d/publish_local_review.py" run $r
python -B -X utf8 "$d/publish_local_review.py" finish $r
python -B -X utf8 "$d/publish_local_grade.py" $r
python -B -X utf8 "$d/publish_trial.py" $r "$w/report.json"
python -B -X utf8 -m pytest -p no:cacheprovider -q $d
```

若要按原始协议使用两阶段 GPT，请在独立目录另起一轮。第二阶段正数 cap 会有额外费用。用 trial_flow.py 的 review 加显式数量上限、finish 和 grade 替代上面三个本机审核步骤。不要在已封存的本机审核目录重试。

若保存了上一轮私有封存，可另行执行 `python -B -X utf8 "$d/view_development.py" artifacts/release09/run1`，复核上一轮误修拦截与无模板候选。旧副本不计入新工程的盲测。
