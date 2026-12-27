# 离线复核、使用和封存

## 读取公开记录

在仓库根目录执行。账本复算和交互页生成只依赖 Python 标准库及仓库文件。页面不请求网络，按项目、注入类型、位号与审批结果筛选，数字基于每条记录重新计算。

```powershell
$d = "09_agent/release09"
python -B -X utf8 "$d/recount_release.py" "$d/report.json"
python -B -X utf8 "$d/view_release.py" "$d/report.json" release-audit.html
```

生成页面使用全新文件名。复算检查每个项目的注入组合、重复位置、精确命中、审批、局部回读、一阶段内的共享请求和费用。要核实实际双图、电气等价及 API 原始回执，需保留本地封存目录。只能从同一批费用中扣除已共享的请求，不能按三种算法重复计费。

## 自有工程与测试

安装项目依赖并按 [ngspice 说明](../inverse09/spice.md) 配置本机仿真。输入目录应有 EAGLE XML 的 `board.sch`、`board.brd`。以下命令完全离线。没有模型意见时只做规则、结构和局部验算，输出的任何预览均需手动复核。

```powershell
python -B -X utf8 "$d/view_release_copy.py" damaged-copy
python -B -X utf8 "$d/view_release_copy.py" damaged-copy --preview new-review
python -B -X utf8 -m pytest -p no:cacheprovider -q $d
```

输出目录需在输入目录外且未被使用。有可逆候选时，`selected` 是完整提议，`local` 是可单独保留的部分。查看 `manual.json` 中每项复核、未消除异议、独立标称和恢复依据。使用前应在编辑器复铺铜、检查连通、核对实际 BOM 及器件工况。嘉立创 EDA 实机复制、独立重开、部分回滚与断点续修另见[原生验收](native/README.md)。

## 主试验重现

下列命令以新目录重新取得相同的公开版本。该操作属于已知工程复现。一个步骤失败需保留该步资料，排查后再进入下一步。重发模型请求可能得到不同答复。默认不发送，只有为 mask 或 review 指定正数上限且进程配置 LCE_GPT_API_KEY 才调用计费接口。上限须能覆盖当时列出的全部 pending 数。不要把密钥写入命令、报告或版本库。

```powershell
$w = "artifacts/reproduce-release"
$r = "$w/run1"
python -B -X utf8 "$d/fresh_release.py" "$w/sources" --fetch
python -B -X utf8 "$d/release_inputs.py" "$w/sources" $r
python -B -X utf8 "$d/release_flow.py" lock $r
python -B -X utf8 "$d/release_flow.py" mask $r
$pending = Read-Host "核对并输入遮值 pending 数"
python -B -X utf8 "$d/release_flow.py" mask $r --cap $pending
python -B -X utf8 "$d/release_flow.py" prepare $r
python -B -X utf8 "$d/release_flow.py" review $r
$pending = Read-Host "核对并输入修后审核 pending 数"
python -B -X utf8 "$d/release_flow.py" review $r --cap $pending
python -B -X utf8 "$d/release_flow.py" finish $r
python -B -X utf8 "$d/release_flow.py" grade $r
python -B -X utf8 "$d/publish_release.py" $r "$w/report.json"
python -B -X utf8 "$d/order_trials.py" $r "$w/orders.json"
```

输入、遮值请求、程序、候选及审批结果分别计算摘要。修后审核仅针对具备送审条件且无本地阻断的预览。载荷逐字节相同时三组共用一个审核回执。已收到回执的请求按摘要校验后复用。若有 `.started` 却无有效回执，先核对本地标记、服务端响应和计费，不可直接删除后重发。经核实需要恢复时参照[既有中断处理](../oneside09/howto.md)。未完成候选单独归档，离线求解可以续跑。每个私有工作进程仅在当前副本内复用同一字节对应的 XML 解析结果，缓存发现变动会中止该步。

## 料号阳性专项和补字段对照

先复现主组并保留规则锁。专项输入来自[另外登记的工程](positive_sources.md)。先做原样解码器的独立离线试验，封存并计分后再执行补厂家字段的配对诊断。后者复用已测输入，单列报告。

```powershell
$p = "$w/positive"
$z = "$p/blind"
python -B -X utf8 "$d/publish_positive_sources.py" "$p/sources" --fetch
python -B -X utf8 "$d/publish_positive.py" freeze $z
python -B -X utf8 "$d/publish_positive.py" solve $z
python -B -X utf8 "$d/publish_positive.py" grade $z --output "$p/positive.json"
```

下列两个带正数 cap 的命令会产生费用。对照把假设的厂家名加入已有订货号所在一侧，保留原来料号、双图、网络、故障方向和位置。模拟字段不证明实际生产物料供应商。

```powershell
$z = "$p/intervention"
python -B -X utf8 "$d/publish_intervention.py" freeze $z --sources "$p/sources"
python -B -X utf8 "$d/publish_intervention.py" mask $z
$pending = Read-Host "核对并输入遮值 pending 数"
python -B -X utf8 "$d/publish_intervention.py" mask $z --cap $pending
python -B -X utf8 "$d/publish_intervention.py" prepare $z
python -B -X utf8 "$d/publish_intervention.py" review $z
$pending = Read-Host "核对并输入修后审核 pending 数"
python -B -X utf8 "$d/publish_intervention.py" review $z --cap $pending
python -B -X utf8 "$d/publish_intervention.py" finish $z
python -B -X utf8 "$d/publish_intervention.py" grade $z --output "$p/intervention.json"
```
