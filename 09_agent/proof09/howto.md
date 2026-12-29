# 离线复算与副本验收

以下命令从开发分支仓库根目录运行。建议使用 Python 3.11 以上。只读报告复算和本地网页生成仅需标准库。完整求解沿用 EAGLE 引擎依赖。所有写入使用全新目录。需要重新运行时，请另外指定输出路径。

## 公开记录核验

```powershell
python -B -X utf8 09_agent/proof09/proof_recount.py
python -B -X utf8 scripts/view_proof09.py artifacts/PCB-Proof09.html
python -B -X utf8 -m pytest -q -p no:cacheprovider 09_agent/proof09
```

交互页面可按工程、故障组、仲裁记录、位号残留、补充几何命中及整板结果筛选。展开一份副本可查看定位、逐项编辑、重开复核与拒绝理由。顶部四项目标与三故障小表固定使用整个主测，其他表格按当前筛选重算。装配差异只覆盖扫描的 R/C 位号。

## 从固定来源重新生成

```powershell
$src = 'artifacts/proof09-repro/sources'
$main = 'artifacts/proof09-repro/main'
$peer = 'artifacts/proof09-repro/peer'
python -B 09_agent/proof09/sources/fresh_proof.py $src --fetch
python -B 09_agent/proof09/proof_batch.py freeze $main --sources $src
python -B 09_agent/proof09/proof_batch.py solve $main
python -B scripts/challenge_proof09.py freeze $peer --sources $src --main $main
python -B scripts/challenge_proof09.py solve $peer
$strict = 'artifacts/proof09-repro/extension'
python -B scripts/template_proof09.py freeze $strict --sources $src --fetch
python -B scripts/template_proof09.py solve $strict
python -B 09_agent/proof09/proof_batch.py verify $main
python -B 09_agent/proof09/proof_batch.py grade $main
python -B scripts/challenge_proof09.py grade $peer
python -B scripts/template_proof09.py grade $strict
python -B 09_agent/proof09/proof_recount.py "$main/report.json"
```

[来源模块](sources/README.md)使用 curl 复取公开仓库固定提交。先核对脚本与源文件，再生成损坏副本和隔离参考。求解程序只读取损坏输入、双图和装配绑定。判决锁定后评分程序重开副本，独立读取参考做比对，最后再验锁。目录按用途分开，未设置操作系统级读权限。对照使用相同清单读取入口。对于没有缺件重建尝试的案例，B、C 共用同一个确定性候选。

额外检查对每个 noPeer 位点注入一次双端缺件。有至少三个可注入位号时，再各做一次同步错值及单侧错值组合，两种都加入独立断开。按原工程、位号和组合固定随机种子。输入摘要与主测或复检相同的案例全部剔除。额外检查与主测使用相同工程，不计入工程数或盲测分母。

严格无模板附加组使用[单独锁定的制造来源](sources/supplement.json)。这两块板在主组封存后独立选取。第一块板有三个可注入位号，未达到主协议至少四个缺件位号的取样要求。第二块板有五页原理图。其余检查与主组一致。沿用相同附加注入器，逐一报告严格无模板子集，其余情形不进入该子集。下一次选板可直接使用 scripts/template_proof09.py 的 exclusions 和 layouts 函数，累计排除主组和附加组用过的来源及预筛记录。

## 对自己的 EAGLE 副本进行复核

按[装配绑定示例](../staged09/howto.md)准备独立的 input 目录，包含 board.sch 和 board.brd。提供同版装配清单和由可信导出流程提供的绑定记录。贴片表缺失时省略对应的选项。out 必须是 input 以外的全新目录。

```powershell
python -B scripts/review_proof09.py input assembly.txt out binding.json --front top.txt --back bottom.txt
```

1. 在 `out/review/audit.json` 中检查冻结算法的候选、逐步核对及原始拒绝理由。最终以 `out/decision.json` 的 allow 和异议记录为准。只有通过新增验收才会生成 `out/review-copy/`，仍需人工签核。
2. 存在待判定的几何候选时，查看 `out/alternatives.json`。可单独预览的首选方案存放于 `out/manual-only/`，永远不进入自动通过目录。
3. 在编辑器内复查约束、额定值、符号朝向、采购字段、隐式供电脚、仿真模型、铜层、原生 DRC/ERC 和制造版本。此入口不修改原始工程，也不向生产系统提交。

直接运行 proof_repair.py 仅用于复现冻结实验。该实验的 accepted 目录含 23 份已知误修，日常请使用上面的复核入口。详见[解盲后的验收规则](../proof_extra09/README.md)。

## GPT 复审与费用

[本次状态](gpt_status.json)与主组独立。沿用[封存原请求及四种候选顺序的核对命令](../iterate09/howto.md#历史-gpt-二审与换序)。正式付费前先核实历史调用标记与成功回执配对，未对账时停止。首份通过后再按余量续跑，原请求、成对请求与附加换序按内容摘要排重。每次恢复都应核对平台账单和令牌账，不公开原始请求、付费凭据或供应商原始回执。
