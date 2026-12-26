# 离线核对与复现实验

从开发分支根目录执行，环境为 Python 3.12 和仓库测试依赖。首次阅读请先看[主测定义](protocol.md)、[二审条件](policy.md)和[嘉立创原生验收](native/README.md)。

## 复核已发布的数据

```powershell
$e = "09_agent/reblind09"
python -B -X utf8 "$e/replay_reblind.py" "$e/report.json"
python -B -X utf8 "$e/view_reblind.py" "$e/report.json" review.html
python -B -X utf8 -m pytest -p no:cacheprovider -q "$e"
```

复核只读本地数据，不需要密钥。用公开计数和逐份结论重算三阶段结果、残留组和额外费用，同时验证第二阶段源码摘要。输出页面需要尚不存在的新文件名。网页按副本统计正式 399 次调用，14 份附加敏感性实验单列在报告中。重算真实 XML 的等价性需要对应本机私有快照。用户项目不应直接进入这套公开工程试验程序。

## 受控复现

```powershell
$root = "artifacts/reblind-reproduction"
$run = "$root/trial"
python -B -X utf8 "$e/fresh_sources.py" "$root/sources" --fetch
python -B -X utf8 "$e/prepare_new.py" "$root/sources" "$run"
python -B -X utf8 "$e/first.py" "$run"
```

[来源清单](sources.json)列出固定顺序、提交、上游许可及文件摘要。前两条命令会下载并验证公开 XML，生成新的实验目录、损坏文件、独立真值区及请求摘要。第三条仅打印待调用数量。程序不以修复效果或模型表现筛选工件。运行目录不可重用。

以下显式发送命令会额外计费，需要为当前进程配置 LCE_GPT_API_KEY。上限是本次冻结协议的边界。示例按顺序执行，只有上一步成功时才进行下一步。推理记录以独占占位文件和请求摘要保护，未决请求不会自动重试。

```powershell
python -B -X utf8 "$e/first.py" "$run" --send 160
python -B -X utf8 "$e/run_pair.py" plan "$run"
python -B -X utf8 "$e/run_pair.py" review "$run" --send-at-most 320
python -B -X utf8 "$e/run_pair.py" seal "$run"
python -B -X utf8 "$e/run_pair.py" grade "$run"
```

- 初审只使用受损副本生成的电路事实。两版共用同一份第一轮回执。plan 冻结第二阶段代码并分别输出旧版决定和新版候选。独立复检针对每份输入执行一次，另外只对实际生成的候选发起修复后二审。两类请求均只读取当下副本，无原件、第一轮诊断或修复范围。
- 本次在 plan 写完各自的阶段清单后就允许 review 读取成熟的请求，以重叠本机计算和网络耗时。顺序执行使用相同的消息格式。候选回执会保留在工作目录，拒绝的候选不能作为最终副本。只有 seal 核对输入、回执和输出摘要，封存全部决定后才可执行 grade。
- `results.json` 记录该批实际输出。由于模型存在随机性，复现时的候选数量、回执和金额会变动。另一个 `masked_ids.py` 专用于本次 14 份临时位号对照，会校验子集大小。公开导出核对本次固定实验数量，不能把其他试验的结果并入。
- 失败处理保持原件只读，所有写出位于全新实验路径。写入前不允许复用目的地。脚本核对受控增量可逆、读回字节、接点和数值。日常项目仍应使用[本地只读检查入口](../field09/howto.md)，不要将试验副本视为自动生产放行。
