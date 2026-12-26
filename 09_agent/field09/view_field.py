"""Offline viewer for released field09 rows. Standard library only."""
import argparse
from decimal import Decimal, InvalidOperation
from html import escape
import json
from pathlib import Path
from string import Template

GROUPS = {"main": "主测", "residual": "部分修复后复核"}
FILTERS = {"mismatch": "最终定位不一致", "miss": "漏报位点", "extra": "多报位点",
           "wrong": "主测误修", "unrestored": "主测故障未完整复原",
           "review": "待人工复核", "rawmiss": "GPT 初判不一致", "match": "最终定位一致"}
# numerator / denominator, or one count. A board may have several related copies.
COMMON = (("最终定位一致", "match", "n"), ("至少命中一处", "hit", "fault"),
          ("正常副本误报", "false", "clean"))
METRICS = {"main": COMMON + (("故障完整复原", "fixed", "fault"), ("误修 / 写出", "wrong", "written")),
           "residual": COMMON + (("待人工复核", "review", "n"),)}


def annotate(row):
    if not isinstance(row, dict) or not all(isinstance(row.get(k), str)
                                            for k in ("id", "board", "group", "kind", "function", "bill")):
        raise ValueError("invalid row metadata")
    if row["group"] not in GROUPS or not all(row[k].strip() for k in ("id", "board", "kind")):
        raise ValueError("unexpected or empty group, board, kind or ID")
    if (not all(type(row.get(k)) is bool for k in ("written", "restored", "review"))
            or not all(type(row.get(k)) is int and row[k] >= 0 for k in ("checked", "total"))):
        raise ValueError("invalid count or outcome")
    for k in ("truth", "raw", "sites"):
        if not isinstance(row.get(k), list) or not all(isinstance(x, str) and x.strip() for x in row[k]):
            raise ValueError("expected lists of site strings")
    try:
        price = Decimal(row["bill"])
    except InvalidOperation:
        raise ValueError("invalid USD estimate") from None
    if not price.is_finite() or price < 0 or abs(price.as_tuple().exponent) > 30:
        raise ValueError("invalid USD estimate")
    truth, raw, sites = (set(row[k]) for k in ("truth", "raw", "sites"))
    flags = ["n", "fault" if truth else "clean", "match" if truth == sites else "mismatch"]
    if truth != raw:
        flags.append("rawmiss")
    if truth & sites:
        flags.append("hit")
    if truth - sites:
        flags.append("miss")
    if sites - truth:
        flags.append("extra")
    if sites and not truth:
        flags.append("false")
    if row["review"]:
        flags.append("review")
    if row["group"] == "main":
        if row["written"]:
            flags.append("written")
            if not row["restored"]:
                flags.append("wrong")
        if truth:
            flags.append("fixed" if row["written"] and row["restored"] else "unrestored")
    return row, flags, format(price.copy_abs(), "f")


def fraction(a, b):
    return f"{a} / {b}" if b else "—"


def panel(group, rows):
    flags = [f for row, f, _ in rows if row["group"] == group]
    items = []
    for label, a, b in METRICS[group]:
        value = fraction(sum(a in f for f in flags), sum(b in f for f in flags))
        items.append(f'<div><dt>{label}</dt><dd data-num="{a}" data-den="{b}">{value}</dd></div>')
    note = ("误修指主测已写出但未完整复原。分母为全部主测写出副本。"
            if group == "main" else "仅复核部分修复后的副本，未计入主测写出、误修或复原统计。")
    return (f'<section data-panel="{group}"><h2>{GROUPS[group]} <small>{len(flags)} 份</small></h2>'
            f'<dl>{"".join(items)}</dl><p>{note}</p></section>')


def options(pairs):
    return "".join(f'<option value="{escape(k)}">{escape(label)}</option>' for k, label in pairs)


def detail(item, places):
    row, flags, price = item
    whole, _, frac = price.partition(".")
    units = whole + frac.ljust(places, "0")
    group = row["group"]
    truth, sites = set(row["truth"]), set(row["sites"])
    outcome = ("仅复核" if group == "residual" else "未写出" if not row["written"]
               else "完整复原" if row["restored"] else "误修")
    badge = "ok" if "match" in flags else "bad"
    review = "待复核" if row["review"] else "—"
    title = "一致" if "match" in flags else "不一致"
    columns = []
    for k, label in (("truth", "真值"), ("raw", "GPT 初判"), ("sites", "最终报警")):
        vals = [f'<li>{escape(x)}</li>' for x in row[k]]
        columns.append(f'<div><b>{label}</b><ul>{"".join(vals) or "<li>无</li>"}</ul></div>')
    def tags(values):
        return "、".join(escape(x) for x in sorted(values)) or "无"
    note = ("<p>复核时仅将电容标记 UF 统一为 uF，原理图和 PCB 均已匹配原件。"
            "此处保留冻结判分。</p>" if row.get("unitMatch") is True else "")
    return f'''<details data-board="{escape(row["board"])}" data-group="{group}"
 data-kind="{escape(row["kind"])}" data-flags="{" ".join(flags)}" data-price="{units}">
<summary class="cells"><b>{escape(row["board"])}</b><span>{GROUPS[group]}</span>
<span>{escape(row["kind"])}</span><span class="{badge}">{title}</span>
<span class="{"bad" if "wrong" in flags else ""}">{outcome}</span>
<span>{review}</span><i aria-hidden="true"></i></summary>
<div class="body"><small>副本编号　{escape(row["id"])}</small>
<p>{escape(row["function"]) or "未提供功能说明"}</p>{note}<div class="cols">{"".join(columns)}</div>
<p><b>最终漏报</b>　{tags(truth-sites)}　　<b>最终多报</b>　{tags(sites-truth)}</p>
<small>已核约束 {row["checked"]} 项　·　RC 器件 {row["total"]} 个　·　费用估算 {price} 美元</small>
</div></details>'''


def render(report):
    if not isinstance(report, dict) or not isinstance(report.get("rows"), list):
        raise ValueError("expected a report with rows")
    rows = [annotate(row) for row in report["rows"]]
    places = max([2] + [len(price.partition(".")[2]) for _, _, price in rows])
    def choices(field):
        return options((x, x) for x in sorted({row[field] for row, _, _ in rows}))
    matches = sum(r.get("unitMatch") is True for r in report["rows"])
    extra = (f"<p>全组另有 {matches} 份仅因电容单位大小写未通过。下方保留冻结成绩，详情中列明差异。</p>"
             if matches else "")
    return PAGE.substitute(extra=extra,panels="".join(panel(g, rows) for g in GROUPS),
                           boards=choices("board"), kinds=choices("kind"), groups=options(GROUPS.items()),
                           flags=options(FILTERS.items()), rows="\n".join(detail(r, places) for r in rows),
                           places=places, count=len(rows))

PAGE = Template("""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';script-src 'unsafe-inline';base-uri 'none';form-action 'none'">
<title>工程副本复核 · LCE-SpecGuard</title><style>
*{box-sizing:border-box}body{margin:0;background:#eef4f1;color:#163835;
font:15px/1.65 "Segoe UI","Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{padding:28px 22px 52px;max-width:1190px;margin:auto}
header{border-radius:17px;background:#103639;padding:26px 30px;color:white}
header small{letter-spacing:1.3px;color:#9ce6cb}h1{font-size:30px;margin:4px 0}
header p,section p{margin:5px 0 0}header p{color:#daede5}
nav,section{background:white;border-radius:15px;border:1px solid #d5e5df;margin-top:15px;padding:20px 24px}
nav,.bar{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
select,button{background:white;color:#123d38;border-radius:7px;border:1px solid #c4d9d1;padding:7px 9px;
font:inherit;min-width:115px;max-width:100%}button{cursor:pointer;background:#eef7f3}
:focus-visible{outline:3px solid #27937f;outline-offset:1px}
.cards{display:grid;grid-template-columns:1fr 1fr;gap:14px}
h2{font-size:18px;margin:0;display:flex;gap:12px;align-items:center}
h2 small{background:#e5f5ef;padding:2px 10px;color:#126d5b;border-radius:8px}
small,section>p,footer{font-size:14px;color:#526d67}dl{display:flex;flex-wrap:wrap;gap:10px 18px;margin:15px 0 8px}
dt{font-size:13px;color:#42605b}dd{font-size:21px;font-weight:700;margin:0}
output{color:#075f50;font-weight:650}.bar{justify-content:space-between}
.cells{display:grid;grid-template-columns:.65fr 1.25fr 1.7fr 1fr 1fr .7fr 18px;gap:8px;
align-items:center;padding:10px 12px;overflow-wrap:anywhere}
.head{background:#f3f8f6;color:#45675f;font-weight:600;font-size:14px;margin-top:10px}
summary{list-style:none;cursor:pointer}summary::-webkit-details-marker{display:none}
i:after{content:"＋";font-style:normal;color:#417167}details[open] i:after{content:"－"}
details{border-bottom:1px solid #e1ebe7}summary:hover,details[open]{background:#eff8f4}
.ok{color:#00674e}.bad{color:#ab3a19;font-weight:650}.body{padding:8px 16px 16px;overflow-wrap:anywhere}
.cols{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin:10px 0}
.cols>div{background:white;border-radius:8px;padding:10px 14px}
ul{margin:4px 0 0;padding-left:17px}footer{padding:12px}#empty{text-align:center;padding:25px}
[hidden]{display:none!important}@media(max-width:950px){.cards{display:block}nav>*{flex:1 1 auto}}
@media(max-width:730px){main{padding:10px}header,section,nav{padding:14px}h1{font-size:24px}
.head{display:none}.cells{grid-template-columns:1fr 1.4fr 1.2fr;position:relative;padding:12px 16px 12px 3px}
.cells i{position:absolute;right:0;top:10px}.cells span:nth-child(4):before{content:"定位"}
.cols{display:block}.cols>div{margin-bottom:7px}.body{padding:9px}.bar{margin-bottom:8px}}
@media(max-width:540px){nav{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}
nav>*{min-width:0;width:100%}nav button{grid-column:1/-1}
dl{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}output{font-size:14px}}
@media print{nav{display:none}body{background:white}details{break-inside:avoid}}
</style></head><body><main>
<header><small>LCE-SpecGuard　/　FIELD 09</small><h1>工程副本 · 故障定位与修复复核</h1>
<p>主测与部分修复后复核分开统计。下方数字随筛选更新，均按副本计数，同一工程可含多份相关副本。</p>$extra</header>
<nav aria-label="筛选副本">
<select id="board" aria-label="工程"><option value="">全部工程</option>$boards</select>
<select id="group" aria-label="分组"><option value="">全部组别</option>$groups</select>
<select id="kind" aria-label="注入分类"><option value="">全部注入分类</option>$kinds</select>
<select id="flag" aria-label="复核条件"><option value="">全部结果</option>$flags</select>
<button type="button" id="clear">重置筛选</button></nav>
<div class="cards">$panels</div>
<section><div class="bar"><h2>副本明细</h2><output id="count" aria-live="polite">$count 份</output>
<button type="button" id="toggle">展开筛选结果</button></div>
<p>定位一致要求最终报警与真值的位点集合完全相同。命中至少一处只统计有故障副本。正常副本为真值为空的对照。横线表示分母为零或该项不适用。</p>
<div class="head cells"><span>工程</span><span>分组</span><span>注入分类</span>
<span>最终定位</span><span>写出结果</span><span>人工复核</span></div>
$rows<p id="empty" hidden>没有符合条件的副本，请调整筛选。</p></section>
<footer>展开逐份查看电路功能、位点和已核约束。副本复原指标以报告中的写出和完整复原记录为准。金额按可见行累加。本页只读取已发布的结果，筛选无需联网。</footer>
</main><script>
const el = id => document.getElementById(id);
const rows = Array.from(document.querySelectorAll("details"));
const panels = Array.from(document.querySelectorAll("[data-panel]"));
const selects = ["board","group","kind","flag"].map(el);
const places = $places;
function totalUSD(list) {
  const units=list.reduce((v,row)=>v+BigInt(row.dataset.price),0n).toString().padStart(places+1,"0");
  return units.slice(0,-places)+"."+units.slice(-places);
}
function refreshToggle(){
  const visible=rows.filter(r=>!r.hidden);
  el("toggle").disabled=!visible.length;
  el("toggle").textContent=visible.length && visible.every(r=>r.open)?"收起筛选结果":"展开筛选结果";
}
function filterRows(){
  const [board,group,kind,flag]=selects.map(menu=>menu.value);
  const counts={main:{},residual:{}};
  const visible=[];
  for(const row of rows){
    const d=row.dataset, tags=d.flags.split(" ");
    row.hidden=Boolean((board && d.board!==board)||(group && d.group!==group)||
                       (kind && d.kind!==kind)||(flag && !tags.includes(flag)));
    if(row.hidden) continue;
    visible.push(row);
    const bucket=counts[d.group];
    for(const tag of tags) bucket[tag]=(bucket[tag]||0)+1;
  }
  for(const panel of panels){
    const c=counts[panel.dataset.panel];
    panel.querySelector("small").textContent=(c.n||0)+" 份";
    for(const dd of panel.querySelectorAll("dd")){
      const n=c[dd.dataset.num]||0, d=c[dd.dataset.den]||0;
      dd.textContent=d?n+" / "+d:"—";
    }
  }
  el("count").textContent=visible.length+" / "+rows.length+" 份　·　"+totalUSD(visible)+" 美元";
  el("empty").hidden=visible.length!==0;
  refreshToggle();
}
for(const select of selects) select.addEventListener("change",filterRows);
el("clear").onclick=()=>{for(const select of selects) select.value="";filterRows();};
el("toggle").onclick=()=>{
  const open=rows.some(r=>!r.hidden&&!r.open);
  for(const row of rows) if(!row.hidden) row.open=open;
  refreshToggle();
};
for(const row of rows) row.addEventListener("toggle",refreshToggle);
filterRows();
</script></body></html>
""")


def unique(items):
    obj = dict(items)
    if len(items) != len(obj):
        raise ValueError("duplicate JSON key")
    return obj


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = json.loads(args.report.read_bytes(), object_pairs_hook=unique)
    extra = args.report.with_name("unit_recheck.json")
    if extra.is_file():
        audit = json.loads(extra.read_bytes(), object_pairs_hook=unique)["results"]
        for row in report["rows"]:
            rec = audit.get(row["id"])
            if rec and row["written"] and row["group"]=="main" and rec["frozen"]==row["restored"]:
                row["unitMatch"] = rec["normalized"] and not rec["frozen"]
    page = render(report)
    with args.output.open("x", encoding="utf8", newline="\n") as output:
        output.write(page)
