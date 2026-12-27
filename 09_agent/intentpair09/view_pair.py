"""Generate a standalone, offline comparison from the scored, public intentpair09 ledger.

    python view_pair.py report.json out.html

The view recomputes ratios from case records, never from rounded summaries.
Only the displayed public fields are copied. No report, API or project imports.
"""
import argparse
from decimal import Decimal
import json
from pathlib import Path


def money(raw):
    n = Decimal(str(raw))
    if not n.is_finite() or n < 0 or n.as_tuple().exponent < -24 or n.adjusted() > 8:
        raise ValueError("invalid USD receipt")
    return n


def project(report):
    """Allow-list nested fields too. Reject duplicate identifiers and invalid counts."""
    out = {key: str(report[key]) for key in ("model", "effort", "seal")}
    calls = report["fees"]["calls"]
    if type(calls) is not int or calls < 0:
        raise ValueError("invalid call count")
    total = money(report["fees"]["usd"])
    bills = [money(row["bill"]) for row in report["rows"]]
    scale = max(6, *(-v.as_tuple().exponent for v in [total, *bills]))

    def units(v):
        p, q = v.as_integer_ratio()
        return str(p * 10 ** scale // q)

    def labels(item, name):
        values = item[name]
        if not isinstance(values, list) or not all(isinstance(x, str) for x in values):
            raise ValueError("invalid " + name)
        return values

    def flags(item, names):
        if any(type(item[key]) is not bool for key in names):
            raise ValueError("invalid decision")
        return {key: item[key] for key in names}

    out.update(calls=calls, total=units(total), scale=scale, rows=[])
    seen = set()
    for row, bill in zip(report["rows"], bills):
        rec = {k: str(row[k]) for k in ("id", "board", "kind", "group")}
        if rec["group"] not in ("main", "residual") or rec["id"] in seen:
            raise ValueError("duplicate case or invalid group")
        seen.add(rec["id"])
        rec.update(flags(row, ["templateFree", "noPeer", "through", "freeThrough",
                               "nonRepeatThrough", "commonFault"]))
        rec.update({k: labels(row, k) for k in ("truth", "probe", "guards", "barriers")})
        rec["bill"] = units(bill)
        for name in "ABC":
            item = row[name]
            arm = dict(flags(item, ["offered", "correct", "written", "ok", "preview", "previewOK"]),
                       sites=labels(item, "sites"))
            for key in ("commonPreview", "commonWritten"):
                count = item[key]
                if type(count) is not int or not 0 <= count <= sum(x.startswith("common:") for x in rec["truth"]):
                    raise ValueError("invalid restored component count")
                arm[key] = count
            rec[name] = arm
        before, after = rec["B"], rec["C"]
        expected = before["written"] and not rec["guards"]
        if (after["written"] != expected or after["ok"] != (expected and before["correct"])
                or any(before[k] != after[k] for k in
                       ("sites", "offered", "correct", "preview", "previewOK", "commonPreview"))):
            raise ValueError("C may only block B")
        if any(len(set(rec[k])) != len(rec[k]) for k in ("truth", "probe")):
            raise ValueError("duplicate label")
        # Omit arbitrary solver traces and request metadata from the distributable HTML.
        rec["steps"] = [dict(flags(step, ["accepted", "pending"]), site=str(step["site"]),
                             cause=str(step["cause"]), residual=labels(step, "residual"))
                        for step in row.get("steps", [])]
        rec["priorSteps"] = row.get("priorSteps", 0)
        if type(rec["priorSteps"]) is not int or rec["priorSteps"] < 0:
            raise ValueError("invalid prior step count")
        rec["devices"] = len(row.get("devices") or [])
        audit = row.get("cf") or {}
        rec["audit"] = {k: audit[k] for k in ("passives", "usable", "measured", "scenarios", "weak")
                        if type(audit.get(k)) is int and audit[k] >= 0}
        out["rows"].append(rec)
    return out


# Keep the actual page arithmetic portable to standalone JavaScript tests.
LOGIC = r"""
const versions=['A','B','C'];
const count=(rows,p)=>rows.filter(p).length;
const sum=(rows,f)=>rows.reduce((total,r)=>total+f(r),0);
const cost=rows=>rows.reduce((total,r)=>total+BigInt(r.bill),0n);
const broken=r=>r.truth.length>0;
const wrong=x=>x.written&&!x.ok;
const refused=x=>x.correct&&!x.written;
const missed=(r,k)=>r.truth.filter(s=>!r[k].sites.includes(s));
const extra=(r,k)=>r[k].sites.filter(s=>!r.truth.includes(s));
const unequal=(r,k)=>missed(r,k).length+extra(r,k).length>0;
const hit=(r,sites)=>r.truth.filter(s=>sites.includes(s)).length;
const triplet=r=>r.truth.length===3;
const lost=r=>r.truth.filter(s=>s.startsWith('lost:'));
function ratio([n,d]){return d?(100*n/d).toFixed(1)+'%':''}
function fraction([n,d]){return n+' / '+d}
const blueprints=(rs,f)=>new Set(rs.filter(f).flatMap(r=>lost(r).map(s=>JSON.stringify([r.board,s])))).size;
const wasVetoed=r=>r.guards.length>0&&r.B.written&&!r.C.written;
const hasPreview=x=>x.preview&&x.previewOK;
const rejectedPreview=(r,k)=>broken(r)&&hasPreview(r[k])&&!r[k].written;
const reasonName=new Map(Object.entries({
 'unpaired bus bias':'总线上拉缺少配对',
 'unbalanced bus bias':'总线上拉阻值明显失衡',
 'unloaded timer control stub':'定时器控制端悬空',
 'oscillator load mismatch':'晶振两侧负载不匹配',
 'single oscillator load':'晶振仅有单侧负载',
 'terminal gap':'接点存在间隙',
 'series nominal':'串联支路标称值异常',
 'channel asymmetry':'通道不对称',
 'inferred value disputed':'推断值存在异议',
 'rating needs confirmation':'额定参数待核实',
 'step verification':'单步核验失败',
 'conditional nominal':'标称值依赖工况假设',
 'iteration limit':'已达迭代上限',
 'unresolved drilled vacancy':'通孔缺件尚未排除',
 'prior analysis incomplete':'前序分析未完成',
 'unresolved original alert':'原始告警尚未消除',
 'remaining electrical evidence':'仍有电气异常证据',
 'combined inverse failed':'组合逆向验证失败',
 'circuit check':'工况电路验算未通过',
 'independent reconstruction differs':'独立重建结果不一致',
 'assumptions only':'仅有假设支持',
 'reverted step':'步骤已回滚',
 'joint pin and parameter':'引脚与参数联合求解',
 'drilled terminals':'通孔端点匹配',
 'independent paired geometry':'双端几何匹配',
 'prior verified prefix':'前序核验通过步骤',
 'cross-domain':'跨端核对',
 'specified nominal':'标称值依据',
 'symmetric channels':'对称通道',
 'new unverifiable passive':'新增无法核验的无源器件',
 'inventory drift':'两端器件清单不一致',
 'unresolved capacitor alternatives':'电容容值仍有多个候选',
 'unexpected rewire':'原有器件连接发生意外变化',
 'multiple inferred nominals':'多个标称值同时依赖推断',
 'unmeasured reconstruction':'重建器件未取得反事实测量',
 'indistinguishable in network':'网络响应难以区分候选',
 'mixed bank with inferred nominal':'混合容量电容组中存在推断值'
}));
const explain=x=>reasonName.get(x)||x;
function vetoes(rs){
 const flagged=rs.filter(r=>r.guards.length), vetoed=rs.filter(wasVetoed);
 const reasons=new Map();
 for(const r of flagged)for(const reason of new Set(r.guards)){
  if(!reasons.has(reason))reasons.set(reason,{flags:0,blocked:0,wrong:0,correct:0});
  const t=reasons.get(reason);
  t.flags++;
  if(wasVetoed(r)){t.blocked++;if(wrong(r.B))t.wrong++;if(r.B.ok)t.correct++}
 }
 return {flags:flagged.length,blocked:vetoed.length,already:count(flagged,r=>!r.B.written),
   wrong:count(vetoed,r=>wrong(r.B)),correct:count(vetoed,r=>r.B.ok),reasons};
}
function metrics(rows,k){
 const good=rows.filter(r=>!broken(r)), defects=rows.filter(broken);
 const alert=r=>!!r[k].sites.length;
 const points=sum(rows,r=>r.truth.length);
 const group=fn=>[count(defects,r=>fn(r)&&r[k].ok),count(defects,fn)];
 const common=sum(defects,r=>count(r.truth,s=>s.startsWith('common:')));
 const previews=defects.filter(r=>hasPreview(r[k]));
 const slots=new Map();
 for(const r of rows)if(r.templateFree)for(const site of lost(r)){
  const id=JSON.stringify([r.board,site]);
  slots.set(id,!!slots.get(id)||r[k].ok);
 }
 return {
  accuracy:[count(rows,r=>broken(r)===alert(r)),rows.length],
  falseAlarm:[count(good,alert),good.length],
  alarm:[count(defects,alert),defects.length],
  locate:[sum(rows,r=>hit(r,r[k].sites)),points],
  allFound:[count(defects,r=>!missed(r,k).length),defects.length],
  exact:[count(defects,r=>!unequal(r,k)),defects.length],
  repair:[count(rows,r=>r[k].ok),defects.length],
  error:[count(rows,r=>wrong(r[k])),count(rows,r=>r[k].written)],
  refused:[count(defects,r=>refused(r[k])),count(rows,r=>r[k].correct)],
  previewLoss:[count(previews,r=>!r[k].written),previews.length],
  previewSuccess:[previews.length,defects.length],
  commonPreview:[sum(defects,r=>r[k].commonPreview),common],
  commonWritten:[sum(defects,r=>r[k].commonWritten),common],
  single:group(r=>r.truth.length===1&&lost(r).length>0),
  common:group(r=>r.commonFault),through:group(r=>r.through),noPeer:group(r=>r.noPeer),
  freeThrough:group(r=>r.freeThrough),nonRepeatThrough:group(r=>r.nonRepeatThrough),
  triple:[count(rows,r=>triplet(r)&&r[k].ok),count(rows,triplet)],
  missing:[count(defects,r=>r.templateFree&&r[k].ok),count(defects,r=>r.templateFree)],
  positions:[count([...slots.values()],Boolean),slots.size]
 };
}
function pair(rows,from,to){
 const bad=rows.filter(r=>wrong(r[from])),good=rows.filter(r=>r[from].ok);
 return {
  blocked:[count(bad,r=>!r[to].written),bad.length],
  fixed:[count(bad,r=>r[to].ok),bad.length],
  lost:[count(good,r=>!r[to].written),good.length],
  newError:count(rows,r=>!wrong(r[from])&&wrong(r[to])),
  gained:count(rows,r=>!r[from].ok&&r[to].ok),
  dropped:count(rows,r=>r[from].ok&&!r[to].ok)
 };
}
function usd(raw,scale){
 const s=String(raw).padStart(scale+1,'0');
 return '$'+s.slice(0,-scale)+'.'+s.slice(-scale);
}
function eligible(r,f){
 if(r.group!==f.group||f.board&&r.board!==f.board||f.kind&&r.kind!==f.kind)return false;
 if(f.search&&!([r.id,r.board,...r.truth,...versions.flatMap(k=>r[k].sites)].join(' ').toLowerCase().includes(f.search.toLowerCase())))return false;
 const v=f.version, x=r[v];
 return ({
  all:true,normal:!broken(r),defect:broken(r),triple:triplet(r),
  missing:lost(r).length>0,free:r.templateFree,multi:r.truth.length>1,
  wrong:wrong(x),refused:refused(x),success:x.ok,alarm:!broken(r)&&!!x.sites.length,
  miss:!!missed(r,v).length,extra:!!extra(r,v).length,unequal:unequal(r,v),
  single:lost(r).length===1&&r.truth.length===1,common:r.commonFault,through:r.through,
  freeThrough:r.freeThrough,noPeer:r.noPeer,nonRepeatThrough:r.nonRepeatThrough,
  saved:wasVetoed(r)&&wrong(r.B),loss:wasVetoed(r)&&r.B.ok,
  veto:wasVetoed(r),inactive:r.guards.length>0&&!r.B.written,
  gain:!r.A.ok&&r.B.ok,newError:!wrong(r.A)&&wrong(r.B),
  preview:x.preview,previewLoss:rejectedPreview(r,v),guard:r.guards.length>0,barrier:r.barriers.length>0
 })[f.focus];
}
"""

PAGE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>设计意图、参数求解与独立复核 · 同组复核</title>
<style>
:root{--ink:#152c37;--green:#006b61;--line:#d6e2e1;--dim:#516872;--bad:#b23f21}
*{box-sizing:border-box}body{margin:0;background:#f0f4f4;color:var(--ink);font:15px/1.6 system-ui,"Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{width:min(1120px,95%);margin:auto;padding:24px 0}header,section,nav{background:white;border:1px solid var(--line);border-radius:15px;padding:20px 24px;margin-bottom:14px}
header{padding:30px;background:#102d39;color:white;position:relative;overflow:hidden;isolation:isolate}
header svg{position:absolute;right:0;top:0;opacity:.45;height:100%;z-index:-1}header small{letter-spacing:2px;color:#98ebcc}header p{color:#c3d8db}
h1,h2,p{margin:0}h1{font-size:clamp(22px,3vw,33px);line-height:1.4;margin:8px 0}h2{font-size:18px;margin:0 0 8px}
small,.sub{font-size:13px;color:var(--dim)}b{color:var(--green)}.bad{color:var(--bad)}.bill{font-size:17px;margin:12px 0 0;color:#fff}#error{color:#ffcb93}#safety{border-left:5px solid #19786c}#safety details{margin-top:8px;padding:6px 0}.note{overflow-wrap:anywhere}
nav{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;align-items:end}label{font-size:13px;color:var(--dim);min-width:0}
select,input,button{border:1px solid #b8caca;background:white;color:var(--ink);padding:9px;border-radius:7px;line-height:1.4;min-height:42px;max-width:100%;width:100%;display:block;margin:4px 0 0;font-family:inherit;font-size:14px}
button,summary,select{cursor:pointer}button{background:#095c57;color:white;border-color:transparent}button:hover{background:#133c44}
:focus-visible{outline:3px solid #e59234;outline-offset:3px}.wide{grid-column:span 2}#scope{grid-column:1/-1;font-size:14px;background:#ecf7f3;padding:9px 12px;border-radius:7px}
table{border-collapse:collapse;width:100%;table-layout:fixed;margin:12px 0}tr{border-bottom:1px solid var(--line)}td,th{padding:9px 12px;vertical-align:middle;text-align:left}
th{font-size:14px;font-weight:600}thead th{background:#eff4f5;color:#234656}th:first-child{width:28%}td:last-child,thead th:last-child{background:#edf8f4}
td strong,td small{display:block}td strong{font-size:18px;line-height:1.3}meter{width:100%;height:8px;display:block;appearance:none;background:#e1e9eb;border:none;border-radius:5px;margin-top:3px}
meter::-webkit-meter-bar{background:#e1e9eb;border:0}meter::-webkit-meter-optimum-value{background:#408c88}meter::-moz-meter-bar{background:#408c88}
.risk meter::-webkit-meter-optimum-value{background:#c46e43}.risk meter::-moz-meter-bar{background:#c46e43}
.compare,.cols{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin:12px 0}
article{padding:14px;border:1px solid var(--line);border-radius:10px;background:#f8fafa;overflow-wrap:anywhere}
article p{font-size:14px;margin-top:4px}.compare p{display:flex;justify-content:space-between;flex-wrap:wrap;gap:4px}
details{border-top:1px solid var(--line);padding:12px 0;overflow-wrap:anywhere}
summary{font-weight:600;line-height:1.9}summary span{font-weight:400}summary small{display:block;padding-left:16px}
.code{font:13px/1.5 Consolas,monospace;overflow-wrap:anywhere}.note{padding:10px 12px;border-radius:7px;margin:8px 0;background:#f0f5f5;font-size:14px}
#pager{display:flex;gap:14px;align-items:center;justify-content:center}#pager button{max-width:110px}button:disabled{opacity:.4;cursor:default}
@media(max-width:750px){nav{grid-template-columns:1fr 1fr}.cols,.compare{grid-template-columns:1fr}header svg{opacity:.16}header,section,nav{padding:14px}main{padding-top:10px}th,td{padding:8px 5px;font-size:13px}td strong{font-size:16px}}
@media(max-width:480px){th,td{padding:7px 3px;font-size:12px}td strong{font-size:14px}td small{font-size:11px}th:first-child{width:25%}section{padding:12px 9px}body{font-size:14px}nav{gap:8px}thead th span{display:block}}
</style></head>
<body><main>
<header>
<svg viewBox="0 0 340 200" aria-hidden="true"><g fill="none" stroke="#77d9bd" stroke-width="2">
<path d="M340 42H220l-52 52H70m270-30H230l-54 54h-55m219-33H240l-57 57h-38l-62 62M320 0l-22 22H190l-42 42H96m244 42h-90l-85 85v9"/>
<g stroke-width="4"><circle cx="62" cy="94" r="7"/><circle cx="113" cy="118" r="7"/><circle cx="87" cy="64" r="7"/></g></g></svg>
<small>LCE-SPECGUARD　/　INTENT PAIR 09</small><h1>设计意图、参数求解与独立复核</h1>
<p id="inventory"></p><p id="cost" class="bill"></p><p id="error" role="alert"></p>
</header>
<section aria-label="同组方法说明"><b>A　上轮闭环</b>　复跑 loop09 正式流程。<br>
<b>B　联合求解</b>　增加设计意图与参数联合求解、双端缺件重建。<br>
<b>C　反事实复核</b>　沿用 B 的定位和预览，仅可阻止原定写出。三版共享回执。</section>
<nav aria-label="筛选同一批副本">
<label>评测组<select id="group"><option value="main">主测</option><option value="residual">残留复检</option></select></label>
<label>工程<select id="board"></select></label>
<label>注入类型<select id="kind"></select></label>
<label>结果筛选参考版<select id="version"><option value="C">C　反事实复核</option><option value="B">B　联合求解</option><option value="A">A　上轮闭环</option></select></label>
<label>比较范围<select id="focus"></select></label>
<label class="wide">查找案例或位号<input id="search" type="search" placeholder="输入案例编号、位号或焊盘"></label>
<button id="reset">重置筛选</button><div id="scope" aria-live="polite"></div></nav>
<section id="safety"><h2>独立复核与实际拦截</h2><p id="vetoCount"></p>
<details><summary>查看触发理由和求解未决数量</summary><div id="vetoTypes"></div></details><p class="sub">仅对 B 已准许写出的副本计算实际拦截。同一副本可以触发多个理由，理由行不可相加。联合求解阶段的未决条件单列。</p></section>
<section><h2 id="heading"></h2><p class="sub" id="rule"></p>
<table aria-label="同案对照"><thead><tr><th scope="col">指标</th><th scope="col">A <span>上轮闭环</span></th><th scope="col">B <span>联合求解</span></th><th scope="col">C <span>反事实复核</span></th></tr></thead><tbody id="body"></tbody></table>
<div id="probe" class="note"></div><div class="sub" id="why"></div></section>
<section id="changes"><h2>同案放行变化</h2>
<p class="sub">前一版误修且后一版未写出，计为误修转未写出。只有 B → C 的变化能归因于反事实复核。</p><div class="compare" id="pairs"></div></section>
<section><h2>逐案复核</h2><p class="sub">展开查看位点、漏定位、多报、拦截依据和逐项结果。所有费用只按副本计一次。</p>
<div id="cases"></div><div id="pager"></div></section>
<footer class="sub">同一工程的副本存在相关性。独立位置按工程与缺件位号去重。仅比较本组故障注入，原生工程的验收另列。
<p class="code" id="seal"></p></footer>
<noscript>请启用本地 JavaScript 查看交互报告。</noscript>
</main><script type="application/json" id="records">__DATA__</script>
<script>
__LOGIC__
const $=id=>document.getElementById(id);
const data=JSON.parse($('records').textContent),rows=data.rows;
const put=(id,text)=>$(id).textContent=text;
function add(box,tag,text='',cls=''){
 const node=document.createElement(tag);node.textContent=text;node.className=cls;box.append(node);return node;
}
const dollars=raw=>usd(raw,data.scale);
const values=(rs,k)=>[...new Set(rs.map(r=>r[k]))].sort();
const kinds={lost:'双端缺件',open:'接点断路',value:'单侧错值',common:'同步错值',clean:'干净对照',order:'重排',notation:'等价标注'};
const kind=k=>k.split('-').map(x=>kinds[x]||x).join(' + ');
const labels=a=>a.length?a.join('、'):'无';
const fmt=v=>v[1]?ratio(v)+' · '+fraction(v):fraction(v);
const main=()=>$('group').value==='main';
put('inventory',values(rows,'board').length+' 个工程　·　'+count(rows,r=>r.group==='main')+' 份主测　·　'+count(rows,r=>r.group==='residual')+' 份复检　·　'+data.model+' / '+data.effort);
put('cost','按成功回执计价 '+dollars(data.total)+'　·　'+data.calls+' 次调用');
if(cost(rows)!==BigInt(data.total))put('error','逐案合计 '+dollars(cost(rows))+'，与总账不符，请复核费用归属。');
put('seal','封存摘要　'+data.seal);
function options(id,items){
 const node=$(id);node.replaceChildren();
 for(const [key,label] of items)node.add(new Option(label,key));
}
options('board',[['','全部工程'],...values(rows,'board').map(x=>[x,x])]);
function groupOptions(){
 options('kind',[['','全部类型'],...values(rows.filter(r=>r.group===$('group').value),'kind').map(x=>[x,kind(x)])]);
 const v=$('version').value+' 版';
 const common={all:'所有副本',normal:'干净对照',defect:'有故障',missing:'含双端缺件',single:'单独双端缺件',
 common:'含同步错值',through:'通孔缺件',noPeer:'非重复缺件',nonRepeatThrough:'非重复通孔缺件',
 free:'最严无模板',freeThrough:'最严无模板且通孔',multi:'多故障',triple:'三故障联合',
 alarm:v+'误报',miss:v+'漏定位',extra:v+'多报位置',unequal:v+'定位不完全一致'};
 const gate={wrong:v+'误修',refused:v+'误拒',success:v+'完整恢复',saved:'C 拦下 B 的误修',loss:'C 拦下 B 的正确写出',
 gain:'B 新增成功（对 A）',newError:'B 新增误修（对 A）',preview:v+'有预览',previewLoss:v+'等价预览未写出',
 guard:'独立复核触发否决',veto:'复核实际改变写出',inactive:'触发否决但 B 已拒',barrier:'求解存在未决条件'};
 options('focus',Object.entries(main()?{...common,...gate}:common));
}
function table(rs){
 const m=versions.map(k=>metrics(rs,k)),body=$('body');body.replaceChildren();
 put('heading',main()?'主测同组比较':'残留复检同组比较');
 put('rule',main()?'准确率按是否报警计算。定位须同时匹配类型、位号与适用焊盘。':'每版定位已合并独立扫描结果。复检只评估残留，不计入自动修复。');
 const names={accuracy:'有无故障准确率',falseAlarm:'干净副本误报率',alarm:'故障报警率',locate:main()?'逐故障定位率':'残留精确检出率',allFound:'全部故障命中',exact:'命中且无多报'};
 if(main())Object.assign(names,{repair:'端到端修复成功率',error:'误修 / 写出',refused:'误拒 / 正确候选',previewLoss:'等价预览未写出',previewSuccess:'等价预览 / 故障副本',
 single:'单独缺件整案恢复',triple:'三故障整案恢复',common:'含同步错值整案恢复',
 commonPreview:'同步错值预览改对',commonWritten:'同步错值写出改对',
 through:'通孔缺件整案恢复',noPeer:'非重复整案恢复',nonRepeatThrough:'非重复通孔整案恢复',
 missing:'无模板整案恢复',freeThrough:'无模板通孔整案恢复',positions:'无模板位置曾成功'});
 for(const [k,name] of Object.entries(names)){
  const tr=add(body,'tr'),risk=['error','refused','falseAlarm','previewLoss'].includes(k);
  add(tr,'th',name).scope='row';
  for(const a of m){
   const td=add(tr,'td','',risk?'risk':''),v=a[k];
   add(td,'strong',ratio(v),risk&&v[0]?'bad':'');add(td,'small',fraction(v));
   if(v[1]){const bar=add(td,'meter');bar.max=v[1];bar.value=v[0];bar.setAttribute('aria-label',name)}
  }
 }
 const good=rs.filter(r=>!broken(r));
 put('probe',main()?'选中缺件位置去重后　共 '+blueprints(rs,()=>true)+' 处　·　通孔 '+blueprints(rs,r=>r.through)+' 处　·　非重复 '+blueprints(rs,r=>r.noPeer)+' 处　·　最严无模板 '+blueprints(rs,r=>r.templateFree)+' 处。':
 '独立扫描对照　残留命中 '+fmt([sum(rs,r=>hit(r,r.probe)),sum(rs,r=>r.truth.length)])+'　干净副本报警 '+fmt([count(good,r=>r.probe.length>0),good.length]));
 put('why','全部故障命中允许额外多报。分母为零时百分比留空。'+(main()?'误拒分母是正确的拟放行候选。预览损耗分母是所有等价预览，含未进入放行流程的副本。误修含只修复部分故障。同步错值改对按位号逐件统计。端到端以所有故障副本为分母。无模板位置曾成功要求该位置至少有一份选中副本整案恢复。':''));
 $('safety').hidden=!main();
 if(main()){
  const v=vetoes(rs);
  put('vetoCount','触发否决 '+v.flags+' 份，B 已拒 '+v.already+' 份，实际拦截 '+v.blocked+' 份。其中拦下误修 '+v.wrong+' 份，损失正确写出 '+v.correct+' 份。');
  const types=$('vetoTypes');types.replaceChildren();
  for(const [name,t] of v.reasons)add(types,'p',explain(name)+'　触发 '+t.flags+' · 实际拦截 '+t.blocked+' · 误修 '+t.wrong+' · 正确写出 '+t.correct,'note');
  add(types,'p','存在求解未决条件 '+count(rs,r=>r.barriers.length>0)+' 份。');
 }
 $('changes').hidden=!main();const panel=$('pairs');panel.replaceChildren();
 if(main())for(const [a,b] of [['A','B'],['B','C'],['A','C']]){
  const p=pair(rs,a,b), box=add(panel,'article');add(box,'b',a+' → '+b);
  for(const [title,val] of [['误修转未写出',fmt(p.blocked)],['误修改对',fmt(p.fixed)],['正确转未写出',fmt(p.lost)],['新增误修',p.newError+' 份'],['新增成功 / 失去成功',p.gained+' / '+p.dropped+' 份']]){
   const row=add(box,'p',title);add(row,'span',val)
  }
 }
}

function condition(r,k){
 const x=r[k];
 if(main())return x.ok?'整案恢复':wrong(x)?'误修':refused(x)?'正确候选被拒':x.offered?'未放行':'无候选';
 return !broken(r)?(x.sites.length?'干净板报警':'无报警'):missed(r,k).length?'残留遗漏':extra(r,k).length?'命中且多报':'完整命中';
}
function detail(r){
 const box=add($('cases'),'details'),title=add(box,'summary',r.board+'　'+kind(r.kind)+(r.templateFree?' · 最严无模板':'')+'　');
 for(const k of versions){
  const bad=main()?wrong(r[k])||refused(r[k]):unequal(r,k);
  add(title,'span',k+' '+condition(r,k)+'　',bad?'bad':'');
 }
 add(title,'small',r.id+'　'+dollars(r.bill)+'　'+(broken(r)?r.truth.length+' 处故障':'干净对照'));
 add(box,'p','核验真值　'+labels(r.truth),'note');
 const flags=[r.noPeer&&'非重复',r.through&&'通孔',r.templateFree&&'最严无模板',r.commonFault&&'含同步错值'].filter(Boolean);
 if(flags.length)add(box,'p','分组　'+flags.join(' · '),'sub');
 if(!main())add(box,'p','独立扫描　'+labels(r.probe));
 const cols=add(box,'div','','cols');
 for(const [i,k] of versions.entries()){
  const x=r[k],col=add(cols,'article');
  add(col,'b',k+'　'+['上轮闭环','联合求解','反事实复核'][i]);
  add(col,'p','定位　'+labels(x.sites));
  add(col,'p','漏定位　'+labels(missed(r,k)),missed(r,k).length?'bad':'');
  add(col,'p','多报　'+labels(extra(r,k)),extra(r,k).length?'bad':'');
  if(main()){
   add(col,'p','预览　'+(!x.preview?'无':x.previewOK?'等价':'未等价'));
   add(col,'p','拟放行　'+(!x.offered?'否':x.correct?'正确候选':'错误候选'));
   if(r.commonFault)add(col,'p','同步错值改对　预览 '+x.commonPreview+' · 写出 '+x.commonWritten);
   add(col,'p','写出　'+(x.written?(x.ok?'已恢复':'误修'):'未写出'));
  }
 }
 if(main()){
  if(wasVetoed(r))add(box,'b',wrong(r.B)?'C 拦下 B 的误修':'C 误拒 B 的正确写出',wrong(r.B)?'':'bad');
  else if(r.guards.length)add(box,'b','独立复核触发否决，B 原本就未写出');
  add(box,'p','反事实复核否决　'+labels(r.guards.map(explain)));
  const a=r.audit;
  if(a.passives!==undefined&&a.measured!==undefined)add(box,'p','反事实测量　'+a.measured+' / '+a.passives+' 个无源器件');
  add(box,'p','联合求解未决　'+labels(r.barriers.map(explain)));
  add(box,'p','已验证前缀 '+r.priorSteps+' 步　·　器件约束 '+r.devices+' 项','sub');
  if(r.steps.length){
   const history=add(box,'details');add(history,'summary','联合求解记录 · '+r.steps.length+' 步');
   for(const [i,t] of r.steps.entries()){
    add(history,'p',(i+1)+'　'+t.site+'　'+explain(t.cause)+'　'+(t.accepted?'保留':'未采纳')+(t.pending?' · 待核':''));
    add(history,'p','步骤后残留　'+labels(t.residual),'sub');
   }
  }
 }
}
const size=15;
function page(rs,start=0){
 $('cases').replaceChildren();$('pager').replaceChildren();
 if(!rs.length){add($('cases'),'p','没有匹配的副本，可重置筛选。','note');return}
 for(const r of rs.slice(start,start+size))detail(r);
 if(rs.length<=size)return;
 function button(label,offset){
  const el=add($('pager'),'button',label);
  el.disabled=offset<0||offset>=rs.length;
  el.onclick=()=>{page(rs,offset);$('cases').parentElement.scrollIntoView()};
 }
 button('上一页',start-size);
 add($('pager'),'span',(1+start/size)+' / '+Math.ceil(rs.length/size));
 button('下一页',start+size);
}
function refresh(){
 const f=Object.fromEntries(['group','board','kind','version','search','focus'].map(k=>[k,$(k).value.trim()]));
 const rs=rows.filter(r=>eligible(r,f)),bad=count(rs,broken);
 put('scope',values(rs,'board').length+' 个工程　·　'+rs.length+' 份副本　·　'+bad+' 份故障　·　'+(rs.length-bad)+' 份干净　·　'+sum(rs,r=>r.truth.length)+' 个故障　·　小计 '+dollars(cost(rs)));
 table(rs);page(rs);
}
for(const key of ['board','kind','focus'])$(key).onchange=refresh;
$('group').onchange=()=>{groupOptions();refresh()};
$('version').onchange=()=>{
 const current=$('focus').value,k=$('kind').value;
 groupOptions();$('focus').value=current;$('kind').value=k;refresh();
};
$('search').oninput=refresh;
$('reset').onclick=()=>{$('group').value='main';$('version').value='C';$('board').value='';$('search').value='';groupOptions();refresh()};
groupOptions();refresh();
</script>
</body></html>
"""


def render(report):
    payload = json.dumps(project(report), ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    payload = payload.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    return PAGE.replace("__LOGIC__", LOGIC).replace("__DATA__", payload)


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("report", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    if args.report.resolve() == args.output.resolve():
        cli.error("choose a separate HTML path")
    html = render(json.loads(args.report.read_bytes()))
    args.output.write_text(html, encoding="utf-8")


if __name__ == "__main__":
    main()
