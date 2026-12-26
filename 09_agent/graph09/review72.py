"""Render a self-contained, offline review of the published multiple-choice answers."""
import argparse
from html import escape
from pathlib import Path

from compare72 import DATA, NAMES, SUITES, graph, missing_probe, read, replay, require

LABELS = ["GPT-6 Luna", "Qwen3 1.7B", "Qwen3 4B"]
ROLE = {"address": "传感器地址", "out": "定时器输出", "ce": "充电使能",
        "missing": "双端缺件", "multi": "多故障复验"}
WORDS = {"high": "高", "low": "低", "enabled": "允许", "disabled": "禁止",
         "0x76": "0x76", "0x77": "0x77"}
REASONS = {"unique": "候选中只有一项满足目标", "ambiguous": "存在多个可行值，应保留复核",
           "none": "没有候选满足目标，应保留复核", "pass": "两条支路均合格",
           "primary": "原缺件支路仍不合格", "secondary": "独立支路仍不合格"}


def fraction(k, n):
    return f"<b>{100*k/n:.2f}%</b> <small>{k}/{n}</small>"


def table(summary, variant):
    if variant == "graph":
        titles = ["答对", "缺陷检出", "正常误报 ↓", "整对均对"]
    elif variant == "missing":
        titles = ["答对", "选对唯一值", "正确保留", "整对均对"]
    else:
        titles = ["答对", "残留检出", "正常误报 ↓", "整对均对"]
    rows = []
    for name, model in zip(LABELS, NAMES, strict=True):
        if variant == "graph":
            x = summary["graph"][model]
            middle = [(x["hits"], x["defects"]), (x["falseAlerts"], x["normal"])]
        elif variant == "missing":
            x = summary["missing"][model]["byTask"]["missing"]
            middle = [(x["unique"]["recovered"], x["unique"]["n"]),
                      (x["defer"]["retained"], x["defer"]["n"])]
        else:
            x = summary["missing"][model]["byTask"]["multi"]
            middle = [(x["hits"], x["positives"]), (x["falseAlerts"], x["negatives"])]
        cells = [(x["correct"], x["n"]), *middle, (x["flips"], x["pairs"])]
        rows.append(f"<tr><th>{name}</th>" + "".join(
            f"<td>{fraction(*pair)}</td>" for pair in cells) + "</tr>")
    cols = "".join(f"<th>{title}</th>" for title in titles)
    return ('<div class="scroll"><table><thead><tr><th>模型</th>' + cols +
            '</tr></thead><tbody>' + "".join(rows) + '</tbody></table></div>')


def questions(data):
    cases, _ = graph._verified()
    missing = missing_probe._cases()
    for suite, (probe, n) in SUITES.items():
        answers = data["suites"][suite]["choices"]
        for idx, job in enumerate(probe.prepare(n)):
            key = job["case"]
            if suite == "graph":
                _, scenario, label = cases[key]
                task = scenario["task"]
                truth = WORDS[label["expected"][scenario["ref"]]]
                target = WORDS[label["target"]]
                reason = "设计目标为 " + target + ("，满足目标" if target == truth else "，存在缺陷")
            else:
                _, task, category, truth = missing[key]
                reason = REASONS[category]
            choices = [answers[m][idx] for m in NAMES]
            classes = ["all"]
            if len(set(choices)) != 1:
                classes.append("split")
            if truth not in choices:
                classes.append("none")
            if choices[0] != truth:
                classes.append("err")
            if choices[0] == "未知":
                classes.append("unknown")
            if task == "multi" and truth == "残留":
                classes.append("residual")
            title = f"{idx+1:02}　{ROLE[task]}"
            cells = "".join(
                f'<span class="{"right" if v == truth else "wrong"}">'
                f'{"✓" if v == truth else "×"} {escape(v or "无效")}</span>' for v in choices)
            text = escape(job["messages"][0]["content"])
            label = ("图推理" if suite == "graph" else "缺件与多故障") + f" · 第 {idx+1} 题"
            yield (f'<details data-kind="{task}" data-flags="{" ".join(classes)}">'
                   f'<summary class="cells"><span>{title}</span><strong>{escape(truth)}</strong>{cells}'
                   f'<i></i></summary><div class="body"><b>{label}　·　{escape(reason)}</b>'
                   f'<p>{text}</p><small>{escape(key)}　·　每两道连续题为一对</small></div></details>')


def render(data):
    s = replay(data)
    require(s == data["summary"], "published score changed")
    options = "".join(f'<option value="{k}">{v}</option>' for k, v in ROLE.items())
    budget = s["cost"]
    return (PAGE.replace("@@GRAPH@@", table(s, "graph"))
            .replace("@@MISSING@@", table(s, "missing"))
            .replace("@@MULTI@@", table(s, "multi"))
            .replace("@@ALL@@", budget["full72"]["usd"])
            .replace("@@NEW@@", budget["new70"]["usd"])
            .replace("@@OPTIONS@@", options)
            .replace("@@ROWS@@", "\n".join(questions(data))))

PAGE = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';script-src 'unsafe-inline'">
<title>三模型同题对照 · LCE-SpecGuard</title><style>
*{box-sizing:border-box}body{margin:0;background:#f1f5f3;color:#172f34;font:15px/1.6 "Segoe UI","Microsoft YaHei",sans-serif;
font-variant-numeric:tabular-nums}main{max-width:1110px;margin:auto;padding:36px 24px 60px}
header{background:#103438;color:#fff;padding:28px 36px 30px;border-radius:16px;position:relative;overflow:hidden}
header:after{content:"";position:absolute;right:-95px;bottom:-125px;width:300px;height:300px;border-radius:50%;
border:1px solid #5c9486;box-shadow:0 0 0 18px #103438,0 0 0 19px #487770,0 0 0 40px #103438,0 0 0 41px #3c6562}
header>*{position:relative;z-index:1}header p{margin:8px 0 0;color:#dbebe6;max-width:82%}
header small{color:#9ce5ca;font-weight:600;letter-spacing:1px}h1{font-size:30px;margin:7px 0 4px}
h2{margin:0 0 12px;font-size:19px}h2 em{font:600 13px/1.4 "Segoe UI",sans-serif;
color:#166357;background:#e1f1eb;border-radius:6px;padding:4px 8px;margin-right:11px}
section{padding:22px 26px;background:white;border:1px solid #dce6e2;border-radius:14px;margin-top:18px}
section>p,footer{margin:10px 0 0;color:#4b6363;font-size:14px}
table{border-spacing:0;width:100%;table-layout:fixed;min-width:750px}
td,th{padding:8px 12px;text-align:right;border-bottom:1px solid #eaf0ed}
th:first-child{text-align:left;width:145px}thead th,.labels{font-size:13px;font-weight:600;color:#49655f;background:#f4f8f6}
tr:last-child>*{border:none}table small{display:inline-block;min-width:42px;color:#617774}
.scroll{overflow:auto}.cells{display:grid;grid-template-columns:1.45fr .85fr 1fr 1fr 1fr 24px;align-items:center;gap:8px;
padding:10px 14px;min-width:735px}.cells span:not(:first-child),.cells strong,.cells b{text-align:center}
details{border-bottom:1px solid #e3ece9;min-width:735px}details[open],summary:hover{background:#f2f9f6}
summary{list-style:none;cursor:pointer}summary::-webkit-details-marker{display:none}i:after{content:"＋";color:#52716c}
details[open] i:after{content:"－"}.right{color:#056f56}.wrong{color:#a13b19;font-weight:600}
.body{padding:10px 18px 16px;max-width:920px}.body small{color:#536961}.body p{line-height:1.85;margin:7px 0}
nav{display:flex;gap:12px;align-items:center;margin:12px 0;flex-wrap:wrap}
select{font:inherit;border-radius:6px;color:#173d3d;background:white;border:1px solid #c3d3cf;padding:6px 9px}
output{font-weight:600;color:#17645a;margin-left:auto}footer{padding:4px 8px}
[hidden]{display:none!important}@media(max-width:700px){main{padding:12px}header,section{padding:16px}
h1{font-size:24px}header p{max-width:100%}header:after{display:none}output{margin:0}h2{font-size:17px}}
</style></head><body><main>
<header><small>LCE-SpecGuard　 /　 2026.12.26</small>
<h1>三模型同题对照</h1>
<p>72 道合成题 · 每个模型独立作答 · 216 份判断</p>
<p>GPT-6 Luna 共计 $@@ALL@@，其中本次新增 $@@NEW@@。按返回用量与标准短上下文单价核算。</p></header>
<section><h2><em>48</em>图推理　单引脚变化</h2>@@GRAPH@@
<p>同一电路只改一个引脚，观察判断是否随之改变。“未知”计错，正常题只统计明确误报。整对均对要求两侧都判断正确。</p></section>
<section><h2><em>12</em>双端缺件　候选阻值</h2>@@MISSING@@
<p>每题都已知缺件位置。只有一个可行值时应选出该值，无解或多解时应选择“保留”。</p></section>
<section><h2><em>12</em>多故障复验　残留判断</h2>@@MULTI@@
<p>6 题两条支路均合格，6 题仍有故障。两组单独计数，每题对应 16.67 个百分点。</p></section>
<section id="review"><h2>逐题复核</h2><p>展开一行查看原题和评分依据。绿色勾号为答对，红色叉号为答错。左右滑动可查看全部列。</p>
<nav><select id="kind" aria-label="题型"><option value="all">全部题型</option>@@OPTIONS@@</select>
<select id="flag" aria-label="筛选条件"><option value="all">全部判断</option><option value="split">模型有分歧</option>
<option value="none">三个模型都答错</option><option value="err">GPT 答错</option>
<option value="unknown">GPT 答未知</option><option value="residual">仍有残留的题</option></select>
<output id="count" aria-live="polite">72 / 72 题</output></nav>
<div class="scroll"><div class="labels cells"><span>组内题号与题型</span><b>正确答案</b>
<b>GPT-6 Luna</b><b>Qwen3 1.7B</b><b>Qwen3 4B</b></div>@@ROWS@@</div></section>
<footer>仅含合成开发题。未对真实 PCB 自动修复或施工放行进行评分。此页可断网查看，筛选不会发起模型请求。</footer>
</main><script>
const rows = [...document.querySelectorAll("details")];
const kind = document.getElementById("kind"), flag = document.getElementById("flag");
function filterRows(){
 let count=0;
 for(const row of rows){
  const taskMatches=kind.value==="all" || kind.value===row.dataset.kind;
  row.hidden=!(taskMatches && row.dataset.flags.split(" ").includes(flag.value));
  if(!row.hidden)count++;
 }
 document.getElementById("count").textContent=count+" / "+rows.length+" 题";
}
for(const menu of [kind,flag])menu.addEventListener("change",filterRows);
filterRows();
</script></body></html>"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    page = render(read(DATA))
    with args.output.open("x", encoding="utf8", newline="\n") as f:
        f.write(page + "\n")
