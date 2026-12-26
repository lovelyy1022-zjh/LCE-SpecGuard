"""Standalone, offline review of the reblind09 public report. Standard library only."""
import argparse
from collections import Counter
from decimal import Decimal, InvalidOperation
from html import escape
import json
from pathlib import Path
from string import Template

GROUPS = {"main": "主测", "residual": "独立复检"}
STAGES = {"base": "前版", "candidate": "二审前候选", "final": "最终"}
FILTERS = {"blocked": "二审阻断", "stopped": "阻断未完整复原", "held": "阻断已完整复原",
           "bad-final": "最终误修", "bad-candidate": "二审前候选误修", "bad-base": "前版误修",
           "failed": "主测故障未完整复原", "miss": "新检测或复检漏报位点",
           "extra": "新检测或复检多报位点", "different": "两版定位有分歧",
           "normal": "无故障对照", "fault": "有故障副本"}
REPAIR = (("写出数", "written", None), ("误修 / 写出", "bad", "written"),
          ("完整复原 / 故障", "ok", "fault"))
DETECT = (("有无故障判对", "binary", "n"), ("整份定位一致", "exact", "n"),
          ("精确命中位点", "hits", "sites"), ("正常副本误报", "alerts", "normal"))


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def outcome(stage):
    if not stage["written"]:
        return "未写出"
    return "完整复原" if stage["ok"] else "误修"


def annotate(row):
    """Derive all displayed counts from one row, never from a precomputed headline."""
    if not isinstance(row, dict) or any(not isinstance(row.get(k), str)
                                       for k in ("id", "board", "group", "kind", "reason", "bill")):
        raise ValueError("expected string metadata")
    if not all(row[k].strip() for k in ("id", "board", "kind")) or row["group"] not in GROUPS:
        raise ValueError("invalid case metadata")
    if type(row.get("missing")) is not bool:
        raise ValueError("missing must be boolean")
    for key in ("truth", "old", "sites", "second"):
        if not isinstance(row.get(key), list) or not all(isinstance(v, str) and v.strip() for v in row[key]):
            raise ValueError("expected site strings")
    for key in STAGES:
        if not isinstance(row.get(key), dict) or any(type(row[key].get(k)) is not bool
                                                   for k in ("written", "ok")):
            raise ValueError("outcome needs boolean written and ok")
    try:
        bill = Decimal(row["bill"])
    except InvalidOperation:
        raise ValueError("invalid dollar amount") from None
    if not bill.is_finite() or bill < 0 or abs(bill.as_tuple().exponent) > 30:
        raise ValueError("invalid dollar amount")

    main = row["group"] == "main"
    truth = set(row["truth"])
    fault = bool(truth)
    counts = {"n": 1, "fault": int(fault), "normal": int(not fault), "sites": len(truth)}
    flags = ["fault" if truth else "normal"]
    current = "sites" if main else "second"
    for name in ("old", current):
        found = set(row[name])
        counts[name + "-binary"] = int(bool(found) == fault)
        counts[name + "-exact"] = int(found == truth)
        counts[name + "-hits"] = len(found & truth)
        counts[name + "-alerts"] = int(bool(found) and not fault)
    found = set(row[current])
    if truth - found:
        flags.append("miss")
    if found - truth:
        flags.append("extra")
    if found != set(row["old"]):
        flags.append("different")
    if main:
        for key in STAGES:
            stage = row[key]
            written = stage["written"]
            bad = written and not stage["ok"]
            counts[key + "-written"] = int(written)
            counts[key + "-bad"] = int(bad)
            counts[key + "-ok"] = int(fault and written and stage["ok"])
            if bad:
                flags.append("bad-" + key)
        if fault and not counts["final-ok"]:
            flags.append("failed")
        if row["candidate"]["written"] and not row["final"]["written"]:
            flags += ["blocked", "held" if row["candidate"]["ok"] else "stopped"]
    if row["missing"]:
        flags.append("missing")
    for flag in ("blocked", "held", "stopped"):
        counts[flag] = int(flag in flags)
    return row, counts, flags, format(bill.copy_abs(), "f")


def ratio(n, d):
    if not d:
        return "—"
    tenths = (2000*n + d) // (2*d)
    return f"{n}/{d} · {tenths//10}.{tenths%10}%"


def meter(counts, key, den=None):
    attrs = f'data-key="{key}"'
    value = str(counts[key])
    if den:
        attrs += f' data-den="{den}"'
        value = ratio(counts[key], counts[den])
    return f'<b {attrs}>{value}</b>'


def table(counts, labels, fields):
    headings = "".join(f'<th scope="col">{title}</th>' for title, _, _ in fields)
    body = []
    for k, name in labels.items():
        cells = []
        for title, num, den in fields:
            denominator = k + "-written" if den == "written" else den
            cells.append(f'<td data-label="{title}">{meter(counts, k+"-"+num, denominator)}</td>')
        body.append(f'<tr><th scope="row">{name}</th>{"".join(cells)}</tr>')
    return ('<table><thead><tr><th scope="col">判断阶段</th>' + headings +
            '</tr></thead><tbody>' + "".join(body) + '</tbody></table>')


def panel(group, items):
    counts = Counter()
    for r, values, _, _ in items:
        if r["group"] == group:
            counts.update(values)
    start = (f'<section data-panel="{group}"><h2>{GROUPS[group]}'
             f'<small>{meter(counts, "n")} 份 · {meter(counts, "fault")} 份有故障</small></h2>')
    if group == "residual":
        return (start + '<p>部分修复后单独复检，本轮未尝试修复这些副本。按旧检测和独立二审的精确位点比较，'
                '不计入主测的写出、误修或复原。</p>' +
                table(counts, {"old": "旧检测", "second": "独立二审"}, DETECT) + '</section>')
    return (start + '<h3>写出与完整复原</h3>' + table(counts, STAGES, REPAIR)
            + '<div class="stop">二审阻断 ' + meter(counts, "blocked") + ' 份，其中 '
            + meter(counts, "stopped") + ' 份未完整复原，' + meter(counts, "held") + ' 份已完整复原。</div>'
            + '<p>误修指写出但未完整复原，分母为本阶段全部写出。成功率以全部故障副本为分母，只计已写出且完整复原。'
              '二审阻断指候选已写出而最终未写出。</p><h3>故障判断与定位</h3>'
            + table(counts, {"old": "旧检测", "sites": "新检测"}, DETECT) + '</section>')


def locations(row, fields):
    parts = []
    truth = set(row["truth"])
    for key, name in fields.items():
        sites = set(row[key])
        bullets = []
        for site in sorted(sites):
            extra = key != "truth" and site not in truth
            suffix = ' <em>多报</em>' if extra else ""
            bullets.append(f'<li>{escape(site)}{suffix}</li>')
        if not sites:
            bullets.append("<li>无</li>")
        if key != "truth":
            for miss in sorted(truth - sites):
                bullets.append(f'<li><em>漏报</em> {escape(miss)}</li>')
        parts.append(f'<div><b>{name}</b><ul>{"".join(bullets)}</ul></div>')
    return '<div class="evidence">' + "".join(parts) + '</div>'


def detail(item, places):
    r, counts, flags, price = item
    group = r["group"]
    main = group == "main"
    fields = {"truth": "真值", "old": "旧检测"}
    fields.update({"sites": "新检测", "second": "候选二审发现"} if main else {"second": "独立二审"})
    same = counts["sites-exact" if main else "second-exact"]
    label = "定位一致" if same else "定位有差异"
    stage = ""
    if main:
        stage = '<div class="steps">' + "".join(
            f'<span>{title}　<b>{outcome(r[k])}</b></span>' for k, title in STAGES.items()) + '</div>'
    result = ("二审阻断" if "blocked" in flags else outcome(r["final"])) if main else "仅复检"
    price_units = price.partition(".")[0] + price.partition(".")[2].ljust(places, "0")
    missing = '<small>双端缺件</small>' if r["missing"] else ""
    info = escape(json.dumps(counts, separators=(",", ":")))
    return f'''<details data-board="{escape(r["board"])}" data-group="{group}" data-kind="{escape(r["kind"])}"
 data-price="{price_units}" data-counts="{info}" data-flags="{" ".join(flags)}">
<summary class="cols"><strong>{escape(r["board"])}</strong><span>{GROUPS[group]}</span>
<span>{escape(r["kind"])} {missing}</span><span class="{"ok" if same else "bad"}">{label}</span>
<b class="{"bad" if "bad-final" in flags else ""}">{result}</b><i aria-hidden="true"></i></summary>
<div class="body"><div class="meta">副本 {escape(r["id"])}　·　{price} 美元</div>
{locations(r, fields)}{stage}<p>判定依据　{escape(r["reason"]) or "未提供"}</p></div></details>'''


def render(report):
    if not isinstance(report, dict) or not isinstance(report.get("rows"), list):
        raise ValueError("expected report rows")
    items = [annotate(row) for row in report["rows"]]
    places = max([2] + [len(v.partition(".")[2]) for _, _, _, v in items])
    def select(name):
        return {x: x for x in sorted({r[name] for r, _, _, _ in items})}
    def options(mapping):
        return "".join(f'<option value="{escape(k)}">{escape(label)}</option>' for k, label in mapping.items())
    return PAGE.substitute(panels="".join(panel(k, items) for k in GROUPS), groups=options(GROUPS),
                           boards=options(select("board")), kinds=options(select("kind")),
                           flags=options(FILTERS), count=len(items), places=places,
                           rows="\n".join(detail(item, places) for item in items))


PAGE = Template("""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';script-src 'unsafe-inline';base-uri 'none';form-action 'none'">
<title>独立工程盲测 · 修复与二审复核</title><style>
*{box-sizing:border-box}body{margin:0;background:#f1f5f3;color:#153838;
font:15px/1.6 "Segoe UI","Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1170px;margin:auto;padding:30px 24px 48px}
header{background:#103739;color:#fff;padding:26px 32px;border-radius:16px;position:relative;overflow:hidden}
header:after{content:"";position:absolute;right:-56px;bottom:-161px;width:320px;height:320px;
border:1px solid #598982;box-shadow:0 0 0 15px #103739,0 0 0 16px #3b706a,0 0 0 36px #103739,0 0 0 37px #325c5b;
border-radius:50%}header>*{position:relative;z-index:1}header small{color:#a7efda;letter-spacing:1.4px}
h1{font-size:29px;margin:6px 0}header p{max-width:80%;margin:0;color:#deefea}
section,nav{background:white;border:1px solid #d7e4df;border-radius:14px;padding:20px 24px;margin-top:14px}
nav,.bar,.steps{display:flex;align-items:center;gap:11px;flex-wrap:wrap}
nav{position:sticky;top:6px;z-index:2;padding:13px 18px;box-shadow:0 4px 12px #1037390d}
select,button{cursor:pointer;border:1px solid #bfd4cb;border-radius:7px;background:#fff;padding:6px 10px;
font:inherit;color:inherit;max-width:100%}button{background:#e9f5f0;color:#12493f}
label{display:flex;gap:6px;align-items:center}input{accent-color:#046950;width:17px;height:17px}
:focus-visible{outline:3px solid #27967f;outline-offset:1px}output{margin-left:auto;font-weight:650;color:#075e51}
h2{font-size:20px;display:flex;flex-wrap:wrap;align-items:center;gap:12px;margin:0}
h3{font-size:16px;margin:16px 0 5px}h2 small,summary small{color:#176458;background:#e3f4ed;
font-size:13px;font-weight:500;padding:3px 8px;border-radius:6px;white-space:nowrap}
p,footer,.meta{color:#496461;font-size:14px}section p{margin:8px 0}footer{padding:15px 8px}
table{width:100%;border-collapse:collapse;table-layout:fixed}
th,td{text-align:right;padding:10px 11px;border-bottom:1px solid #e5eeeb}
th:first-child{text-align:left;width:16%}thead,.head{background:#f4f8f6;color:#496761;font-size:14px}
td b{font-weight:600}tbody tr:last-child{color:#026852}tbody tr:last-child>*{border-bottom:none}
.stop{padding:8px 12px;background:#eef6f2;font-size:14px;border-radius:7px;margin-top:6px}
.cols{display:grid;grid-template-columns:.55fr .9fr 1.85fr 1fr 1fr 20px;
gap:9px;align-items:center;padding:10px 12px;overflow-wrap:anywhere}
.bar{justify-content:space-between}.head{margin-top:12px}
details{border-bottom:1px solid #e3ece8}summary{list-style:none;cursor:pointer}
summary::-webkit-details-marker{display:none}summary:hover,details[open]{background:#f1f9f6}
i:after{content:"＋";color:#177365;font-style:normal}details[open] i:after{content:"－"}
.body{padding:7px 16px 14px;overflow-wrap:anywhere}.ok{color:#056c53}.bad,em{color:#a23715;font-style:normal}
.evidence{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(210px,100%),1fr));gap:10px;margin:10px 0}
.evidence div{background:white;padding:10px 12px;border-radius:8px}ul{margin:5px 0 0;padding-left:17px}
.steps{gap:8px 24px;color:#315b54}.steps span+span:before{content:"→";color:#558e80;margin-right:18px}
#empty{padding:22px;text-align:center}[hidden]{display:none!important}
@media(max-width:1020px){nav{position:static}select{flex:1 1 auto}th,td{padding:7px 6px;font-size:14px}}
@media(max-width:810px){main{padding:11px}header,section,nav{padding:15px}header:after,thead,.head{display:none}
h1{font-size:24px}header p{max-width:none}h2{font-size:18px}output{margin:0;width:100%}
table,tbody,tr,td,th{display:block}tr{margin-top:8px;padding:8px 11px;border:1px solid #e0eae7;border-radius:8px}
th:first-child{width:100%;padding:2px 0 6px}td{display:flex;justify-content:space-between;padding:3px 0;
font-size:14px;border:0}td:before{content:attr(data-label);color:#516b67}
summary.cols{grid-template-columns:.6fr 1fr 1.1fr;gap:6px;position:relative;padding:11px 15px 11px 4px}
summary span:nth-child(3){grid-row:2;grid-column:1/-1;color:#526e68}
summary span:nth-child(4){grid-row:1;grid-column:3}summary b{grid-row:3;grid-column:1/-1}
summary i{position:absolute;right:0;top:13px}.body{padding:8px}.steps{display:grid}
.steps span+span:before{display:none}}@media print{nav,button{display:none}details{break-inside:avoid}}
</style></head><body><main>
<header><small>LCE-SpecGuard　/　REBLIND 09</small>
<h1>工程副本 · 修复与二审复核</h1>
<p>前版、二审前候选与最终写出分开比较。独立复检单独计分。所有统计随筛选更新，同一工程的多份副本彼此相关。</p></header>
<nav aria-label="筛选副本">
<select id="board" aria-label="工程"><option value="">全部工程</option>$boards</select>
<select id="group" aria-label="分组"><option value="">全部组别</option>$groups</select>
<select id="kind" aria-label="注入类型"><option value="">全部类型</option>$kinds</select>
<select id="flag" aria-label="失败情况"><option value="">全部结果</option>$flags</select>
<label><input type="checkbox" id="missing">双端缺件</label>
<button type="button" id="reset">重置</button><output id="count" aria-live="polite">$count 份</output>
</nav>
$panels
<section><div class="bar"><h2>副本明细</h2><button id="toggle" type="button">展开筛选结果</button></div>
<p>故障判断只比较是否报警。整份定位一致要求报警位点集合与真值完全相同。精确命中按每份副本中相同的完整位点字符串计数，重复位点只计一次。正常对照按真值为空认定，横线表示分母为零。</p>
<p>主测定位比较旧检测与新检测。候选二审发现单列展示。独立复检只比较旧检测与独立二审。</p>
<div class="cols head"><b>工程</b><b>分组</b><b>注入类型</b><b>本轮定位</b><b>最终结果</b></div>
$rows<p id="empty" hidden>没有符合当前条件的副本。请调整筛选。</p></section>
<footer>计费按可见行列出的美元金额累加。页面仅读取已发布记录，未执行新的模型请求或设计写入。</footer>
</main><script>
const el = id => document.getElementById(id);
const fields = ["board","group","kind","flag"].map(el);
const rows = Array.from(document.querySelectorAll("details"), node => ({
  node, tags:node.dataset.flags.split(" "), counts:JSON.parse(node.dataset.counts)
}));
const panels = Array.from(document.querySelectorAll("[data-panel]"));
const places = $places;
function toggleState(){
  const visible = rows.filter(r => !r.node.hidden);
  el("toggle").disabled = !visible.length;
  el("toggle").textContent = visible.length && visible.every(r=>r.node.open) ? "收起筛选结果" : "展开筛选结果";
}
function refresh(){
  const [board, group, kind, flag] = fields.map(menu=>menu.value);
  const missing = el("missing").checked;
  const totals = {main:{}, residual:{}};
  let n=0, amount=0n;
  for(const {node,tags,counts} of rows){
    const d=node.dataset;
    node.hidden=Boolean((board && d.board!==board) || (group && d.group!==group) ||
                  (kind && d.kind!==kind) || (flag && !tags.includes(flag)) || (missing && !tags.includes("missing")));
    if(node.hidden) continue;
    n++; amount+=BigInt(d.price);
    const groupTotals=totals[d.group];
    for(const [key,value] of Object.entries(counts)) groupTotals[key]=(groupTotals[key]||0)+value;
  }
  for(const pane of panels){
    const values=totals[pane.dataset.panel];
    for(const field of pane.querySelectorAll("[data-key]")){
      const a=values[field.dataset.key]||0, b=values[field.dataset.den]||0;
      const percent=b ? (Math.floor((2000*a+b)/(2*b))/10).toFixed(1) : "";
      field.textContent=!field.dataset.den ? String(a) : b ? a+"/"+b+" · "+percent+"%" : "—";
    }
  }
  const units=amount.toString().padStart(places+1,"0");
  el("count").textContent=n+" / "+rows.length+" 份　·　"+units.slice(0,-places)+"."+units.slice(-places)+" 美元";
  el("empty").hidden=n!==0;
  toggleState();
}
for(const menu of [...fields,el("missing")]) menu.addEventListener("change",refresh);
el("reset").onclick=()=>{for(const menu of fields) menu.value="";el("missing").checked=false;refresh();};
el("toggle").onclick=()=>{
  const open=rows.some(r=>!r.node.hidden && !r.node.open);
  for(const r of rows) if(!r.node.hidden) r.node.open=open;
  toggleState();
};
for(const r of rows) r.node.addEventListener("toggle",toggleState);
refresh();
</script></body></html>
""")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    page = render(json.loads(args.report.read_bytes(), object_pairs_hook=unique))
    with args.output.open("x", encoding="utf8", newline="\n") as f:
        f.write(page)
