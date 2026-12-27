# 本机核对与复跑

从仓库根目录运行。成绩复算、生成交互页只用 Python 标准库。电路检查需要项目依赖。完整试验使用 Python 3.12，仿真见 [ngspice 配置](../inverse09/spice.md)。

## 已发布结果

```powershell
$d = "09_agent/intentpair09"
python -B -X utf8 "$d/recount_pair.py" "$d/report.json"
python -B -X utf8 "$d/view_pair.py" "$d/report.json" comparison.html
python -B -X utf8 -m pytest -p no:cacheprovider -q $d
```

交互页可筛选工程、故障组合、通孔、无模板、误拒或误修，并查看每步还剩哪些问题。复算程序按 288 条脱敏逐案记录重算各分层、放行差异和费用。原始文件等价性和模型请求需用本地封存件复核。原生操作另见 [嘉立创 EDA 选择性提交](native/README.md)。

## 自有 EAGLE 工程副本的离线检查

每个输入目录包含 board.sch 和 board.brd。以下四条命令相互独立，`--preview` 指向尚不存在的新目录。

```powershell
python -B -X utf8 "$d/view_audit.py" damaged
python -B -X utf8 "$d/view_audit.py" damaged --candidate changed --edit open:R1.1 --edit value:C2
python -B -X utf8 "$d/view_audit.py" damaged --preview suggestion
python -B -X utf8 "$d/view_audit.py" damaged --preview test4700 --nominal 4700
```

- `open` 为补接点，`value` 改 PCB 单侧值，`common` 两端改值，`lost` 新增器件。核对修后副本必须声明全部实际改动。多处修改重复传入 `--edit`。
- `nominal` 只对唯一通孔落点提供一个待验证假设，单位为 Ω 或 pF。最后一条用于试放一只 4.7 kΩ 电阻时，需先确认空位类型为 R。只有通过几何和逆向检查才生成副本。该命令不调用模型，不覆盖输入，不授权生产写回。
- `audit.response` 按位号列出 1 kHz、1 MHz 两行。每行四个数依次为现值、移除、半值、倍值时的差分导纳幅值，单位 S。能测到影响仍可能有多个电气可行解。结合 [约束和否决规则](policy.md) 阅读。

## 按固定修订重跑

各命令成功后再运行下一条。前半段准备公开工程并封存副本。lock 锁定当前算法。模型服务更新可能改变新回执，运行目录必须另建。

```powershell
$w = "artifacts/paired-reproduction"
$r = "$w/run"
python -B -X utf8 "$d/fresh_pair.py" "$w/sources" --fetch
python -B -X utf8 "$d/pair_inputs.py" "$w/sources" $r
python -B -X utf8 "$d/pair_flow.py" lock $r
```

下段 first、ask、post、review 需要进程环境变量 LCE_GPT_API_KEY，显式给出 cap 会付费。first 指定新增数，ask 和 post 指定含已完成回执在内的上限。review 对变化后可放行的副本再次盲审，先只读查看待发数。上游阶段的回执同时用于三组比较。发现只有 started 标记的未完成任务时程序停止，须先核对请求摘要、网络阶段及有无成功回执。中断记录另存并在费用说明中保留。

```powershell
python -B -X utf8 "$d/pair_flow.py" first $r --cap 288
python -B -X utf8 "$d/pair_flow.py" plan $r
python -B -X utf8 "$d/pair_flow.py" ask $r --cap 2016
python -B -X utf8 "$d/pair_flow.py" rebuild $r
python -B -X utf8 "$d/pair_flow.py" post $r --cap 576
python -B -X utf8 "$d/pair_flow.py" seal $r
python -B -X utf8 "$d/pair_flow.py" prepare $r
python -B -X utf8 "$d/pair_flow.py" review $r
python -B -X utf8 "$d/pair_flow.py" review $r --cap 576
python -B -X utf8 "$d/pair_flow.py" finish $r
python -B -X utf8 "$d/pair_flow.py" grade $r
python -B -X utf8 "$d/publish_pair.py" $r "$w/report.json"
```
