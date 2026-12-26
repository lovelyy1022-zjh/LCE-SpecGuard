# 本机复核及重新运行

在开发分支根目录、Python 3.12 和仓库测试依赖环境运行。入口使用相对路径。先阅读[抽样及计分协议](protocol.md)、[第二阶段冻结口径](policy.md)、[仿真限制](conditions.md)与[原生回放](native/README.md)。

## 只读复核

```powershell
$d = "09_agent/roles09"
python -B -X utf8 "$d/role_score.py" "$d/report.json"
python -B -X utf8 "$d/secondary.py" "$d/report.json"
python -B -X utf8 "$d/view_roles.py" "$d/report.json" review.html
python -B -X utf8 -m pytest -p no:cacheprovider -q "$d"
```

这些步骤不需要密钥。逐份发布的内容包括故障类别、预测及检测位点、独立评分结果、反事实候选及验算摘要、分阶段用量。role_score 核对阶段覆盖、计数和总账。secondary.py 以及测试会再用 scorecard 独立核对分组、误修和完整恢复。交互页需使用不存在的输出路径。原始 XML、模型回执和 ngspice 缓存留在本机，复算逐字节等价需这些证据。私有目录上的 publish_roles.py 会额外核对独立审查请求摘要、未决调用、遮值字段与封存副本。

## 从公开原件重新生成

```powershell
$new = "artifacts/roles-replica"
$r = "$new/trial"
python -B -X utf8 "$d/fresh_roles.py" "$new/sources" --fetch
python -B -X utf8 "$d/role_inputs.py" "$new/sources" $r
python -B -X utf8 "$d/role_calls.py" $r
```

第一次下载固定的[上游文件和许可声明](sources.json)，按 SHA-256 验证后写入新目录。第二步按固定种子生成 288 份副本，写出独立真值区和首轮请求摘要。第三步只盘点调用数。初审数据只含公开项目的电路投影。本程序为受控实验入口，不接收用户的生产设计。

## 显式启动计费和本机仿真

以下步骤限新目录，每条成功后继续。role_calls --send、ask --cap、post --cap 会使用当前进程的 LCE_GPT_API_KEY，按返回用量计费。其他步骤可以在无凭证的单独进程中运行。需要可调用的 ngspice，默认读取 PATH 或 INVERSE_NGSPICE，详见[支路仿真](conditions.md)。本次版本 44.2，详见[运行环境](../inverse09/spice.md)。建议与上述模型调用分开启动本机工作进程。

```powershell
python -B -X utf8 "$d/role_calls.py" $r --send 288
python -B -X utf8 "$d/role_driver.py" plan $r
python -B -X utf8 "$d/role_driver.py" ask $r --cap 864
python -B -X utf8 "$d/role_driver.py" rebuild $r
python -B -X utf8 "$d/role_driver.py" post $r --cap 576
python -B -X utf8 "$d/role_driver.py" seal $r
python -B -X utf8 "$d/role_driver.py" grade $r
python -B -X utf8 "$d/publish_roles.py" $r --export "$new/report.json"
```

- 首轮按明确的新增次数启动。ask 对每份副本独立复检，按需分别做遮值推断与竞争假设推断。post 复核前后两版的写入候选。上限按每份所有阶段都触发设置。相同案例的相同二审请求共用回执，跨案例不共享。复现受模型随机性影响。
- 本轮按依赖流水执行。plan 在首轮回执陆续写完时处理完成项，ask 只读取已写好清单的请求，rebuild 在首轮索引封存后等待两种推断和独立复核回执，post 等待逐份候选。网络命令有独占启动标记，只有已完成且摘要吻合的回执可重用。批量重启时遇到未决发送标记会中止。先检查网络错误和可用的计费凭证。未确认计费的中断尝试需另列。
- seal 依据独立复核只复制获准文件，验收失败的暂存文件不进入最终结果。grade 在所有文件索引匹配后解封真值，并独立计算原件与写出结果的电气等价。复算输出使用全新路径。所有模型推断、支路仿真和原生编辑器试验都在隔离副本开展。

## 评分后复核

```powershell
python -B -X utf8 "$d/physical_scope.py" $r "$new/exposure.json" "$new/scope-physics"
python -B -X utf8 "$d/preview_check.py" $r "$new/previews.json"
python -B -X utf8 "$d/post_guard.py" $r "$new/residual_flags.json"
```

第一条在相同公开原件上分别扫描新旧两版可建模的支路，使用标称的 0.5 倍、原值与 2 倍，原件评分后才可执行。第二条从原件重新制造未选中的故障，用电气等价评分器核对部分预览。未换回原始标称、部分故障被意外更改或者未选对象漂移均不通过。这两项不能改变冻结的预测结果。

第三条在整案放行副本上检查位号空缺和未占用的布线端点。规则在本次评分后加入，不能回填盲测成绩。

## 样板回放与自动测试

原生测试入口与实测版本见[原生验证](native/README.md)，不要对用户工程运行。普通测试默认关闭可选仿真。指定 RUN_ROLE_SPICE=1 会启用实际 ngspice，RUN_ROLE_OLD=1 额外需要本机已下载的旧开发夹具。全库回归从仓库根目录运行 `python -B -X utf8 -m pytest -p no:cacheprovider -q`。旧模块的本地依赖与历史资料开关各自独立。

本次网络调用严格限公开电路投影。首批复核连接中断后，未启动项按原请求摘要和原模型续跑，同案已完成记录只读复用。对一条可证实的握手中断和一条无法确定计费的中断分别补测一次。两次补测的有效回执计入账本，无法确定的原始尝试未虚构用量。
