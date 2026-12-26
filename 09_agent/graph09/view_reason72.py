"""Render a local, offline 72-case review from ordered decisions and recorded checks."""
from argparse import ArgumentParser
from html import escape
from pathlib import Path
import re
from string import Template

from compare72 import SUITES, graph, missing_probe, read
from review72 import ROLE, WORDS, REASONS

COLUMNS = ("luna", "sol", "engine", "final")
NAMES = ("GPT-6 Luna", "GPT-6.2 Sol · 中等推理", "独立电气引擎", "协同结论")
RULES = {"SDO sets bit 0 of the seven-bit address": "七位地址 = 0x76 + SDO 电平值",
         "active-high charge enable": "CE 高电平允许充电，低电平禁止充电",
         "RESET low overrides both comparators": "RESET 为低，优先强制输出低电平",
         "threshold boundary or latch memory": "位于阈值边界或需要锁存器前态"}


def text(value):
    return escape(str(value)) if value is not None else "—"


def level(value):
    return {0: "低", 1: "高"}.get(value, "未知")


def expression(prompt, part):
    """Substitute displayed inputs only. Results come from the recorded checks."""
    if part == "aux":
        match = re.search(r"独立支路现由 (\d+) mV 电源经 (\d+) Ω", prompt)
        return f"I (µA) = {match[1]} × 1000 ÷ {match[2]}" if match else ""
    key = "R" if part == "main" else part
    if key not in ("A", "B", "C", "R"):
        return ""
    resistor = re.search(key + r" 为 (\d+) Ω", prompt)
    if not resistor:
        return ""
    r = resistor[1]
    divider = re.search(r"(\d+) mV 电源经 R 接到输出，输出经 (\d+) Ω", prompt)
    if divider:
        v, low = divider.groups()
        return f"U (mV) = {v} × {low} ÷ ({r} + {low})"
    pull = re.search(r"(\d+) mV 电源经上拉 R .*?吸取 (\d+) µA", prompt)
    if pull:
        return f"U (mV) = {pull[1]} − {pull[2]} × {r} ÷ 1000"
    cap = re.search(r"经 (\d+) nF 电容接地", prompt)
    return f"τ (µs) = {r} × {cap[1]} ÷ 1000" if cap else ""


def evidence(prompt, check):
    """Render one step, escaping imported text before insertion in HTML."""
    kind = check.get("kind")
    net = f'{check.get("net", "—")}（{level(check.get("level"))}）'
    title, description, verdict = "待核对", "", ""
    if "candidate" in check or "branch" in check:
        part = check.get("candidate", check.get("branch"))
        title = {"main": "主支路", "aux": "独立支路", "input": "题面"}.get(part, f"候选 {part}")
        bounds = check.get("range")
        if (check.get("status") == "resolved" and isinstance(bounds, list) and len(bounds) == 2
                and check.get("value") is not None and type(check.get("pass")) is bool):
            unit = check.get("unit") or ""
            expr = expression(prompt, part)
            description = ((expr + "　→　") if expr else "") + (
                f'{check["value"]} {unit}　·　含端点区间 [{bounds[0]}, {bounds[1]}] {unit}')
            verdict = '<b class="yes">符合</b>' if check["pass"] else '<b class="no">超出区间</b>'
    elif kind == "rail":
        title, description = "电平起点", net
    elif kind == "not":
        title = f'{check.get("ref")} · 反相器 {check.get("channel")}'
        description = f'{check.get("inputNet")}（{level(check.get("inputLevel"))}） → {net}'
    elif kind == "input":
        title = f'{check.get("ref")} · {check.get("part")} {check.get("pin")}'
        rule = check.get("rule", "")
        description = net
        if "node_mV" in check and "control_mV" in check:
            description += f'　·　TRIG = THRES = {check["node_mV"]} mV，CONT = {check["control_mV"]} mV'
        if rule:
            description += "　·　" + RULES.get(rule, rule)
        if check.get("answer") is not None:
            description += "　→　" + str(check["answer"])
    elif kind == "unresolved":
        title, description = "未解析网络", net
    if check.get("reason"):
        description += " " + str(check["reason"])
    return (f'<li><strong>{text(title)}</strong><span>{text(description.strip() or "未提供可用验算数据")}'
            f'</span>{verdict}</li>')


def records(data):
    cases, _ = graph._verified()
    branches = missing_probe._cases()
    for suite, (probe, count) in SUITES.items():
        rows = data["suites"][suite]["rows"]
        jobs = probe.prepare(count)
        if not isinstance(rows, list) or len(rows) != len(jobs):
            raise ValueError("incomplete question list")
        for i, (row, job) in enumerate(zip(rows, jobs, strict=True), 1):
            case = job["case"]
            if not isinstance(row, dict) or row.get("case") != case:
                raise ValueError("unexpected case or order")
            if (row["status"] not in ("resolved", "unknown")
                    or type(row["reasoning"]) is not int or row["reasoning"] < 0
                    or not isinstance(row["checks"], list)
                    or not all(isinstance(c, dict) for c in row["checks"])
                    or not all(row[k] is None or isinstance(row[k], str) for k in COLUMNS)):
                raise ValueError("bad evidence or answer type")
            if suite == "graph":
                _, question, label = cases[case]
                task = question["task"]
                truth = WORDS[label["expected"][question["ref"]]]
                target = WORDS[label["target"]]
                note = "设计目标为 " + target + ("，满足目标" if target == truth else "，偏离目标")
            else:
                _, task, category, truth = branches[case]
                note = REASONS[category]
            flags = ["all"]
            if row["luna"] != row["sol"]:
                flags.append("split")
            if row["sol"] != row["engine"]:
                flags.append("conflict")
            if truth not in (row["luna"], row["sol"]):
                flags.append("both")
            if truth not in (row["sol"], row["engine"]):
                flags.append("both-engine")
            if task == "multi" and truth == "残留":
                flags.append("residual")
            if row["final"] != truth:
                flags.append("error")
            if row["status"] == "unknown":
                flags.append("unknown")
            yield dict(num=i, task=task, row=row, truth=truth, flags=flags, note=note,
                       prompt=job["messages"][0]["content"])


def question_html(item):
    row, truth, task = item["row"], item["truth"], item["task"]
    label = ("G" if task in ("address", "out", "ce") else "M") + f'{item["num"]:02}'
    cells = []
    for key, name in zip(COLUMNS, NAMES, strict=True):
        good = row[key] == truth
        cells.append(f'<span class="{"yes" if good else "no"}" data-label="{name}">'
                     f'{"✓" if good else "×"} {text(row[key] or "未答")}</span>')
    steps = "".join(evidence(item["prompt"], entry) for entry in row["checks"])
    status = "已求解" if row["status"] == "resolved" else "未求解"
    return f'''<details data-task="{task}" data-flags="{" ".join(item["flags"])}">
<summary class="columns"><span><code>{label}</code>{ROLE[task]}</span>
<strong data-label="正确答案">{text(truth)}</strong>{"".join(cells)}<i aria-hidden="true"></i></summary>
<div class="body"><div class="meta"><b>{text(item["note"])}</b>
<small>{text(row["case"])}　·　Sol 推理 {row["reasoning"]:,} tokens</small></div>
<p>{text(item["prompt"])}</p><h3>独立引擎验算　<small>{status}</small></h3>
<ol>{steps or "<li>未记录验算步骤</li>"}</ol></div></details>'''


def render(data):
    items = list(records(data))
    groups = [items, items[:48]] + [[x for x in items if x["task"] == t] for t in ("missing", "multi")]
    groups.append([x for x in items if "residual" in x["flags"]])
    if list(map(len, groups)) != [72, 48, 12, 12, 6]:
        raise ValueError("unexpected group sizes")
    matrix = []
    for k, name in zip(COLUMNS, NAMES, strict=True):
        values = [sum(x["row"][k] == x["truth"] for x in group) for group in groups]
        cells = "".join(f'<td><b>{v}</b> / {len(g)}</td>' for v, g in zip(values, groups, strict=True))
        matrix.append(f'<tr><th scope="row">{name}</th>{cells}</tr>')
    options = "".join(f'<option value="{k}">{v}</option>' for k, v in ROLE.items())
    return PAGE.substitute(matrix="".join(matrix), options=options,
                           rows="\n".join(map(question_html, items)))


PAGE = Template("""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';script-src 'unsafe-inline';base-uri 'none';form-action 'none'">
<title>72 道合成题复核 · 模型与电气引擎 · LCE-SpecGuard</title>
<style>
*{box-sizing:border-box}body{margin:0;color:#183638;background:#f0f5f2;
font:15px/1.6 "Segoe UI","Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1140px;padding:30px 24px 54px;margin:auto}
header{background:#0e3539;color:white;border-radius:18px;position:relative;overflow:hidden;padding:25px 32px}
header:after{content:"";position:absolute;width:325px;height:325px;border:1px solid #487870;
border-radius:50%;right:-80px;bottom:-169px;box-shadow:0 0 0 21px #0e3539,0 0 0 22px #42685f,0 0 0 43px #0e3539,0 0 0 44px #345e5e}
header>*{position:relative;z-index:1}header small{letter-spacing:1.6px;color:#9fe8cc;font-weight:700}
h1{font-size:30px;margin:6px 0}header p{margin:0;color:#d4e6df;max-width:75%}
section{margin-top:16px;background:white;border:1px solid #dce6e1;padding:20px 24px;border-radius:14px}
h2{margin:0 0 12px;font-size:19px}h3{font-size:15px;margin:17px 0 7px}h3 small{font-weight:400}
section>p,footer,small{color:#506967;font-size:14px}section>p{margin:7px 0}
footer{padding:14px 8px}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;min-width:720px}
td,th{border-bottom:1px solid #e6eeeb;text-align:right;padding:7px 12px}
th:first-child{text-align:left}td{color:#5a716e}td b{color:#173936;font-size:16px}
td:nth-child(2){background:#eff8f4}tbody tr:last-child>*{border:none}
tbody tr:nth-child(3)>*{border-top:2px solid #bfdbd0}tbody tr:last-child{color:#006653}
thead,.head{color:#456461;background:#f3f8f5;font-weight:600;font-size:14px}
nav,.meta,.heading{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.heading{justify-content:space-between}.heading h2{margin:0}
output{color:#006852;font-weight:bold}nav{margin:13px 0}
select,button,input{border:1px solid #c3d4ce;background:white;padding:7px 10px;
color:#143d3c;font:inherit;border-radius:7px;max-width:100%}input{flex:1;min-width:145px}
button,select,summary{cursor:pointer}button:hover,summary:hover,details[open]{background:#eef8f3}
:focus-visible{outline:3px solid #269f8a;outline-offset:1px}
.columns{display:grid;grid-template-columns:1.42fr .8fr 1fr 1.08fr 1fr 1fr 15px;
align-items:center;gap:7px;padding:10px 12px;text-align:center}
.columns>:first-child{text-align:left}details{border-bottom:1px solid #e0eae6}
summary{list-style:none}summary::-webkit-details-marker{display:none}
code{font:600 13px/1.7 Consolas,monospace;color:#406a65;margin-right:10px}
i:after{content:"＋";font-style:normal;color:#35665e}details[open] i:after{content:"－"}
.yes{color:#016b52}.no{color:#a43717}.columns .no{font-weight:600}
.body{padding:8px 20px 20px;overflow-wrap:anywhere}.meta{justify-content:space-between}
.body p{line-height:1.8;margin:8px 0 14px}.body ol{list-style:none;margin:0;padding:0;background:white;border-radius:8px}
li{display:flex;align-items:baseline;flex-wrap:wrap;gap:6px 16px;padding:9px 12px;border-bottom:1px solid #e7efec}
li strong{min-width:125px;color:#385552}li span{flex:1;min-width:230px}li:last-child{border:none}
[hidden]{display:none!important}#empty{text-align:center;padding:20px}
@media(max-width:800px){
main{padding:10px}header,section{padding:15px}header:after,.head{display:none}
header p{max-width:none}h1{font-size:23px}h2{font-size:17px}
summary.columns{grid-template-columns:1fr 1fr;gap:9px;text-align:left;position:relative;padding:12px 6px}
summary.columns strong{padding-right:19px}summary i{position:absolute;right:5px;top:19px}
[data-label]:before{content:attr(data-label);display:block;color:#506967;font:12px/1.6 "Segoe UI",sans-serif}
.body{padding:7px}li span{min-width:100%}nav>*{flex:1 1 auto}nav input{flex-basis:100%}}
@media print{body{background:white}nav{display:none}details{break-inside:avoid}main{padding:0}}
</style></head><body><main>
<header><small>LCE-SpecGuard　/　离线验算</small>
<h1>72 道合成题 · 模型、引擎与协同复核</h1>
<p>图推理 48 题，双端缺件与多故障复验各 12 题。模型与电气引擎分别计分，协同结论单列。</p></header>
<section><h2>各项答对数</h2>
<div class="scroll"><table aria-label="分组答对数与残留检出">
<thead><tr><th>判断来源</th><th>全部</th><th>图推理</th><th>双端缺件</th><th>多故障</th><th>其中检出残留</th></tr></thead>
<tbody>$matrix</tbody></table></div>
<p>未知和未答计错。缺件题无解或多解时，“保留”为正确判断。残留检出只统计多故障组中实际仍有故障的 6 题，已计入多故障总分。</p>
</section><section><div class="heading"><h2>逐题复核</h2><output id="count" aria-live="polite">72 / 72 题</output></div>
<p>G 代表图推理，M 代表缺件与多故障。每两道连续题为一对。展开查看原题、判分依据和引擎验算。</p>
<nav aria-label="筛选题目"><select id="kind" aria-label="题型"><option value="all">全部题型</option>$options</select>
<select id="flag" aria-label="复核条件"><option value="all">全部判断</option>
<option value="split">Luna 与 Sol 有分歧</option><option value="conflict">Sol 与引擎有分歧</option>
<option value="both">两模型同时错误</option><option value="both-engine">Sol 与引擎同时错误</option>
<option value="residual">实际有残留</option><option value="error">协同未答对</option>
<option value="unknown">引擎未求解</option></select>
<input id="query" type="search" aria-label="搜索题目" placeholder="题号、位号或题面关键词">
<button id="clear" type="button">重置</button><button id="toggle" type="button">展开筛选结果</button></nav>
<div class="columns head"><span>题号与任务</span><b>正确答案</b><b>Luna</b><b>Sol · 中等</b><b>独立引擎</b><b>协同结论</b><i hidden></i></div>
$rows<p id="empty" hidden>暂无匹配题目。请修改条件或重置筛选。</p></section>
<footer>本页使用同一组公开合成开发题，结果限于这些题目。独立工程泛化、实板修复与生产验收均未在这里测试。筛选和展开完全离线。</footer>
</main><script>
const byId = id => document.getElementById(id);
const rows = [...document.querySelectorAll('details')];
const kind = byId('kind'), flag = byId('flag'), query = byId('query'), toggle = byId('toggle');
function updateToggle(){
  const visible = rows.filter(el => !el.hidden);
  toggle.disabled = visible.length === 0;
  toggle.textContent = visible.length && visible.every(el => el.open) ? '收起筛选结果' : '展开筛选结果';
}
function filterRows(){
  let count = 0;
  const term = query.value.trim().toLowerCase();
  for(const row of rows){
    const match = (kind.value === 'all' || kind.value === row.dataset.task)
      && row.dataset.flags.split(' ').includes(flag.value)
      && row.textContent.toLowerCase().includes(term);
    row.hidden = !match;
    if(match) count++;
  }
  byId('count').textContent = count + ' / ' + rows.length + ' 题';
  byId('empty').hidden = count !== 0;
  updateToggle();
}
for(const el of [kind,flag]) el.addEventListener('change',filterRows);
query.addEventListener('input',filterRows);
byId('clear').onclick = () => { kind.value = flag.value = 'all'; query.value = ''; filterRows(); };
toggle.onclick = () => {
  const open = rows.some(el => !el.hidden && !el.open);
  for(const row of rows) if(!row.hidden) row.open = open;
  updateToggle();
};
for(const row of rows) row.addEventListener('toggle',updateToggle);
filterRows();
</script></body></html>
""")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    page = render(read(args.results))
    with args.output.open("x", encoding="utf8", newline="\n") as output:
        output.write(page)
