# 本地检查与复跑

从开发分支仓库根目录执行，示例按 Python 3.12、PowerShell 编写。[协议](protocol.md)定义了分母、封存顺序、允许的修改和验收边界。这里的 EAGLE 输入为配对 XML，嘉立创工程使用单独的[原生适配器](native/README.md)。

## 不联网复算已公开结果

```powershell
$e = "09_agent/field09"
python -B -X utf8 "$e/report_field.py" "$e/report.json"
python -B -X utf8 "$e/view_field.py" "$e/report.json" field-review.html
python -B -X utf8 -m pytest -p no:cacheprovider -q "$e"
```

第一条从逐份记录重数准确、误报、定位、写出、复原和误修，核对每份费用并合计原生调用。只会核对公开记录的内部一致性。要独立核验 XML、编辑器状态及原始响应回执，分别需要对应的本机副本或重新实测。第二条要求新文件名，页面在浏览器本地计算和筛选。第三条使用仓库测试依赖。

## 只读检查单个 EAGLE 文件对

```powershell
python -B -X utf8 "$e/inspect_pair.py" ./board.sch ./board.brd
```

本地入口不调用模型。默认只报告双域差异、位号、支路状态、可计算的理想两元件关系及请求摘要。可选 `--receipt` 读取当前副本对应的本机推理回执，仅接受自有可信来源，摘要用于检测错配。提供 `--copy 新目录` 才尝试导出。单侧差异还须在有独立证据确认原理图正确后指定 `--trust-schematic`。如果电路不属于当前支持的拓扑，或有未覆盖的两脚 R/C、冲突、疑似空位，保留人工检查。该入口比冻结实验的修改对象验收更严格，未单独计入盲测。

- 分析先用库中的 gate/pin 对 pad 的映射确定原理图网络，再比对 PCB contactref。缺接点是网表错误。实际铜线的开路、过孔、焊盘和覆铜仍须通过相应物理检查。
- [计算器](../../src/lce_specguard/field_constraints.py)使用 Ω 和 pF，保留精确分数。单位测试比较电阻的 1 V 电流和电容的 1 Ω 时间常数。工程工作点可能不同。没有明确单位的电容、无法解析的标注或重复分组不自动补默认值。
- [附加检查](postcheck.py)在仅有两件已解析无源件共用中点时，按真实接点尝试 RC 和有明确电压名称的空载分压计算，输出模型建议值域可导出的范围。忽略芯片输入负载、容差和寄生参数。它不改变已冻结成绩。

## 重建公开盲测

```powershell
$e = "09_agent/field09"
$work = "artifacts/field-rerun"
python -B -X utf8 "$e/sources.py" "$work/sources" --fetch
python -B -X utf8 "$e/field_run.py" freeze "$work/run" --sources "$work/sources"
python -B -X utf8 "$e/field_run.py" infer "$work/run"
```

[来源清单](sources.json)固定上游修订、许可文件和输入摘要。每个工作目录仅新建一次。冻结时将故障真值与模型请求分开，记录输入对和请求 SHA-256。最后一条默认只列计划。模型看到公开板的器件标称、器件类型、引脚和网络名、接点差异以及可能空位，不含 XML 全文、注入信息和项目路径。请勿将这条实验流程直接用于保密项目。

只在决定重新付费后，为当前进程提供专用环境变量 `LCE_GPT_API_KEY`，明确选择新增请求数。接口固定为 OpenAI 官方 Chat Completions，不接受模型给出的地址。以下第一条会额外计费。若断线，先核对本机已保存和未决请求，不自动重发。命令中的 160 限全新的一次完整计划。

```powershell
python -B -X utf8 "$e/field_run.py" infer "$work/run" --send 160
python -B -X utf8 "$e/field_run.py" predict "$work/run"
python -B -X utf8 "$e/field_run.py" score "$work/run"
python -B -X utf8 "$e/report_field.py" "$work/replay.json" --export "$work/run"
```

实测以 `consume.py 工作目录` 代替 predict，在请求进行中读取已完成的回执，调用同一冻结判定和写出函数。两种入口只能选一个。score 在全部回执和预测封存后校验摘要才读取真值。错误或未通过复验的候选保留为草稿，不能当作完成修复。实测导出另附两次 `--trace`，分别指向两份本机原生开发回放的工作目录。

嘉立创官方样板的 prepare 与 apply 之间，执行 `python -B -X utf8 "$e/trace_call.py" artifacts/field-native/sampleA --send-one` 可以生成本轮相同格式的 GPT 提案。每次新增一笔调用。只有本地独立几何复算接受该方案后才会在新试验副本中写入。
