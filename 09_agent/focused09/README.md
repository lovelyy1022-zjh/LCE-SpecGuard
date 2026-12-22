# 09 定向复核

默认离线运行。使用 Python 3.11 以上版本，在仓库根目录安装依赖，选择新的输出目录。

~~~powershell
python -m pip install -r requirements.txt
python -B -X utf8 09_agent/focused09/review_focus.py --input 09_agent/frozen/case3_555_breathing/input.json --out tmp/check-555
~~~

打开输出目录的 report.md 查看负载、电容和回流路径。checks.json 保留各条结论的原始端点和证据状态。555 板的 VBUS 供电脚 U4.4 缺少通向 GND 的滤波路径。缺陷板 C1 缺少完整料号对应的厂家原件，耐压待查。5 V × 1.5 = 7.5 V 是项目筛查门槛。

## 本机审查与回放

对新的电气快照，可选用本机回环服务 127.0.0.1:11439 上已安装、摘要匹配的 qwen3:1.7b。仅第一条命令调用模型。回放按原始响应重建结果并比对报告。

~~~powershell
python -B -X utf8 09_agent/focused09/review_focus.py --input new_snapshot.json --local --out tmp/local01
python -B -X utf8 09_agent/focused09/review_focus.py --input new_snapshot.json --replay tmp/local01 --out tmp/replay01
~~~

- 滤波只复核错脚、重复、漏答与矛盾项。逐颗耐压保留证据编号和供电脚，重新查询争议对象。上拉和去耦在路径与元件资料充分时允许一次复核。
- 模型不得借用规则结论补答。answerSource 标示选用首答或复答。缺证、超时或无法定位时保留待查。审查和预检均不执行设计操作。
- [资料来源](../integrated09/SOURCES.md)只包含索引。仓库不提供本地厂家原件、真实会话、模型对话或历史批次封存包。依赖这些文件的测试会显式跳过。trace_first.py 和旧批次工具供持有原始冻结工作树的人核查历史使用。
- 新版在 [20 张新留出板的本机实测](../holdout09/README.md)中首答 10/80，定向复核后 39/80。旧集成版在另 12 张合成板上首答 6/30，复核后 5/30。两批样本不同，不能据此比较两种复核策略。示例和历史板均不再作为新样本计分。
