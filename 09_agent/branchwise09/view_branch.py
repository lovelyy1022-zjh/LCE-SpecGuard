"""Generate a standalone, offline comparison from the scored, public branchwise09 ledger.

    python view_branch.py report.json out.html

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
        rec.update(flags(row, ["sameCandidate"]))
        before, after = rec["A"], rec["B"]
        expected = before["written"] and not rec["guards"]
        if (after["written"] != expected or after["ok"] != (expected and before["correct"])
                or any(before[k] != after[k] for k in
                       ("offered", "correct", "preview", "previewOK", "commonPreview"))):
            raise ValueError("B may only block A")
        def decision(item, flag):
            if not all(isinstance(item[key], str) for key in ("site", "reason")):
                raise ValueError("invalid decision text")
            return dict(flags(item, [flag]), site=item["site"], reason=item["reason"])

        for key in ("scan", "finalScan"):
            if key == "finalScan" and key not in row:
                continue
            scan = row[key]
            if type(scan["scanned"]) is not int or scan["scanned"] < 0:
                raise ValueError("invalid branch count")
            rec[key] = dict(scanned=scan["scanned"], alerts=[decision(t, "block") for t in scan["alerts"]])
        rec["individual"] = [decision(t, "ok") for t in row.get("individual", [])]
        rec["sharedCount"] = len(row.get("shared", {}))
        rec["arbitration"] = [decision(t, "cleared") for t in row["arbitration"]]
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
const wasVetoed=r=>r.guards.length>0&&r.A.written&&!r.B.written;
const same=r=>r.sameCandidate&&r.B.preview&&r.C.preview;
const fresh=r=>r.C.preview&&!r.sameCandidate;
const cExtra=r=>r.C.preview&&!r.B.preview;
const rescued=(r,a,b)=>refused(r[a])&&r[b].ok;
function review(rs){
 const alerts=rs.flatMap(r=>r.scan.alerts),votes=rs.flatMap(r=>r.arbitration);
 const shared=rs.filter(same),initial=rs.filter(cExtra);
 return {scanned:sum(rs,r=>r.scan.scanned),alerts:alerts.length,stops:count(alerts,x=>x.block),
  votes:votes.length,cleared:count(votes,x=>x.cleared),denied:count(rs,r=>r.barriers.length>0),
  shared:shared.length,sharedPreview:count(shared,r=>r.B.previewOK&&broken(r)),
  heldBack:count(shared,r=>r.B.ok&&!r.C.ok),sharedRescue:count(shared,r=>rescued(r,'B','C')),
  fresh:count(rs,fresh),extra:initial.length,extraOK:count(initial,r=>r.C.previewOK&&broken(r)),
  extraWritten:count(initial,r=>r.C.ok),replaced:count(rs,r=>r.B.preview&&r.C.preview&&!r.sameCandidate)};
}
const hasPreview=x=>x.preview&&x.previewOK;
const rejectedPreview=(r,k)=>broken(r)&&hasPreview(r[k])&&!r[k].written;
const reasonName=new Map(Object.entries({
 'independent channel values disagree':'独立通道标称不一致',
 'collector trigger release requires timing review':'集电极触发释放时序待复核',
 'insufficient independent support':'缺少独立依据',
 'independent nominal verified':'独立标称校验通过',
 'preserved marking on separate branch':'独立未改支路保留原标记',
 'contradictory marking':'标记互相矛盾',
 'uncertainty isolated to preserved branches':'不确定项仅涉及未改支路',
 'unbounded operating uncertainty':'工况不确定性未排除',
 'new blind audit not cleared':'新盲审未通过',
 'prior file or operating veto':'既有文件或工况否决',
 'specific objection retained':'保留针对该器件的异议',
 'unproven target':'目标值证据不足',
 'prior electrical objection':'原有电气异议',
 'mapped contact reconnected':'已恢复映射接点连接',
 'unchanged schematic value restored':'已按原理图保留值恢复',
 'independent nominal':'独立标称依据',
 'prior nominal requires review':'既有标称待复核',
 'failed component inspection':'器件验收未通过',
 'unique nominal proof':'唯一标称依据',
 'rating or connection unresolved':'额定值或连接待核实',
 'other change on same component':'同一器件仍有其他变化',
 'nominal inverse failed':'标称逆向校验失败',
 'unresolved nominal conflict':'标称矛盾未解决',
 'unverified edit':'仍有改动未核验',
 'residual after joint rewrite':'联合改写后检测到残留',
 'unresolved input claim':'输入告警未解决',
 'unsupported inferred value':'推断值缺少独立支持',
 'counterfactual circuit check':'反事实电路验算未通过',
 'conflicting component identities':'器件身份冲突',
 'explicit device nominal conflict':'器件明示标称不符',
 'indicator drive above verified test envelope':'指示灯驱动超出测试范围',
 'paired schematic and copper vacancy':'原理图与铜线端点共同指向缺件',
 'timer control stub opposite return':'定时器控制端与回流端存在缺口',
 'unpaired bus bias with aligned drilled vacancy':'总线上拉缺少配对，通孔位置吻合',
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
  if(wasVetoed(r)){t.blocked++;if(wrong(r.A))t.wrong++;if(r.A.ok)t.correct++}
 }
 return {flags:flagged.length,blocked:vetoed.length,already:count(flagged,r=>!r.A.written),
   wrong:count(vetoed,r=>wrong(r.A)),correct:count(vetoed,r=>r.A.ok),reasons};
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
  dropped:count(rows,r=>r[from].ok&&!r[to].ok),
  refused:count(rows,r=>refused(r[to])),
  newRefusal:count(rows,r=>!refused(r[from])&&refused(r[to])),
  rescued:count(rows,r=>rescued(r,from,to)),
  newSuccess:count(rows,r=>!r[from].written&&r[to].ok)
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
  saved:wasVetoed(r)&&wrong(r.A),loss:wasVetoed(r)&&r.A.ok,
  veto:wasVetoed(r),inactive:r.guards.length>0&&!r.A.written,
  gain:!r.B.ok&&r.C.ok,newError:!wrong(r.B)&&wrong(r.C),
  rescue:rescued(r,'B','C'),prevented:wrong(r.B)&&!r.C.written,
  same:same(r),newCandidate:fresh(r),additional:cExtra(r),replaced:r.B.preview&&fresh(r),
  disputed:r.arbitration.length>0,cleared:r.arbitration.some(x=>x.cleared),
  retained:r.arbitration.some(x=>!x.cleared),scan:r.scan.alerts.length>0,
  preview:x.preview,previewLoss:rejectedPreview(r,v),guard:r.guards.length>0,barrier:r.barriers.length>0
 })[f.focus];
}
"""

PAGE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>未改支路扫描与器件级仲裁 · 同组复核</title>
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
<small>LCE-SPECGUARD　/　BRANCHWISE 09</small><h1>未改支路扫描与器件级仲裁</h1>
<p id="inventory"></p><p id="cost" class="bill"></p><p id="error" role="alert"></p>
</header>
<section aria-label="同组方法说明"><b>A　正式基线</b>　复跑 8296cc5 的 intentpair09 最终组。<br>
<b>B　残留否决</b>　沿用 A 的候选，对未改支路的电气异常追加否决。<br>
<b>C　器件仲裁</b>　核对唯一标称依据，逐件审批。可以新增或重算候选、解除异议、拒绝写出。</section>
<nav aria-label="筛选同一批副本">
<label>评测组<select id="group"><option value="main">主测</option><option value="residual">残留复检</option></select></label>
<label>工程<select id="board"></select></label>
<label>注入类型<select id="kind"></select></label>
<label>结果筛选参考版<select id="version"><option value="C">C　器件仲裁</option><option value="B">B　残留否决</option><option value="A">A　正式基线</option></select></label>
<label>比较范围<select id="focus"></select></label>
<label class="wide">查找案例或位号<input id="search" type="search" placeholder="输入案例编号、位号或焊盘"></label>
<button id="reset">重置筛选</button><div id="scope" aria-live="polite"></div></nav>
<section id="safety"><h2>支路复查与审批</h2>
<div class="compare" id="reviews"></div>
<details><summary>查看 B 版否决理由</summary><div id="vetoTypes"></div></details>
<p class="sub">B 实际拦截只计 A 原定写出的案例。同一副本可能触发多条理由。审批按项计数，解除一条异议后仍可能有其他未决条件。</p></section>
<section id="changes"><h2>同案放行变化</h2>
<p class="sub">拦错计前版误修、本版未写出的案例。救回计前版误拒、本版完整恢复的案例。C 可更换候选，所以 B → C 的变化包含重新求解的影响。</p>
<div class="compare" id="pairs"></div><p class="sub">本版误拒按正确候选计算。原本正确写出的案例后来失去成功单独统计，包含换候选后产生的误修。</p></section>
<section><h2 id="heading"></h2><p class="sub" id="rule"></p>
<table aria-label="同案对照"><thead><tr><th scope="col">指标</th><th scope="col">A <span>正式基线</span></th><th scope="col">B <span>残留否决</span></th><th scope="col">C <span>器件仲裁</span></th></tr></thead><tbody id="body"></tbody></table>
<div id="probe" class="note"></div><div class="sub" id="why"></div></section>
 <section><h2>逐案复核</h2><p class="sub">展开查看位点、漏定位、多报、拦截依据和逐项结果。费用按成功回执核算，同阶段共享调用只计一次，分组小计归给首次付费的副本。</p>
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
 const gate={wrong:v+'误修',refused:v+'误拒',success:v+'完整恢复',saved:'B 拦下 A 的误修',loss:'B 误拒 A 的正确写出',
 gain:'C 新增成功（对 B）',newError:'C 新增误修（对 B）',rescue:'C 救回 B 的误拒',prevented:'B 误修且 C 未写出',
 preview:v+'有预览',previewLoss:v+'等价预览未写出',same:'B 与 C 同候选',
 newCandidate:'C 新候选（新增或更换）',additional:'C 新增预览',replaced:'C 更换预览',
 guard:'B 有否决理由',veto:'B 实际拦截',inactive:'触发否决但 A 已拒',barrier:'C 有否决理由',
 scan:'未改支路有告警',disputed:'C 有审批项',cleared:'C 解除异议',retained:'C 保留异议'};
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
 $('safety').hidden=!main();$('changes').hidden=!main();
 if(main()){
  const v=vetoes(rs),q=review(rs);
  const reviews=$('reviews');reviews.replaceChildren();
  function reviewBox(name,lines){
   const box=add(reviews,'article');add(box,'b',name);
   for(const line of lines)add(box,'p',line);
  }
  reviewBox('B　未改支路',[
    '扫描 '+q.scanned+' 项，告警 '+q.alerts+' 条，阻断级 '+q.stops+' 条',
    '有否决理由 '+v.flags+' 份，A 原未写出 '+v.already+' 份',
    '实际拦截 '+v.blocked+' 份，含误修 '+v.wrong+' 份、正确写出 '+v.correct+' 份']);
  reviewBox('C　审批与增量预览',[
    '审批 '+q.votes+' 项，解除 '+q.cleared+' 项，保留 '+(q.votes-q.cleared)+' 项',
    '有否决理由 '+q.denied+' 份，新候选 '+q.fresh+' 份，其中更换 '+q.replaced+' 份',
    '新增预览 '+q.extra+' 份，等价 '+q.extraOK+' 份，完整写出 '+q.extraWritten+' 份']);
  reviewBox('B → C　同一候选',[
    '双文件相同 '+q.shared+' 份，等价预览 '+q.sharedPreview+' 份',
    'B 成功而 C 未恢复 '+q.heldBack+' 份，救回误拒 '+q.sharedRescue+' 份',
    '选取“B 与 C 同候选”查看该组完整指标。']);
  const types=$('vetoTypes');types.replaceChildren();
  if(!v.reasons.size)add(types,'p','所选副本没有 B 版否决理由。');
  for(const [name,t] of v.reasons)add(types,'p',explain(name)+'　触发 '+t.flags+' · 实际拦截 '+t.blocked+' · 误修 '+t.wrong+' · 正确写出 '+t.correct,'note');
  const panel=$('pairs');panel.replaceChildren();
  for(const [a,b] of [['A','B'],['B','C'],['A','C']]){
   const p=pair(rs,a,b), box=add(panel,'article');add(box,'b',a+' → '+b);
   for(const [title,val] of [['拦错 / 前版误修',fmt(p.blocked)],['本版误拒 / 其中新增',p.refused+' / '+p.newRefusal],['救回前版误拒',p.rescued+' 份'],
      ['误修改对',p.fixed[0]+' 份'],['新增误修',p.newError+' 份'],['新增成功 / 失去成功',p.gained+' / '+p.dropped+' 份']]){
    const row=add(box,'p',title);add(row,'span',val)
   }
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
  add(col,'b',k+'　'+['正式基线','残留否决','器件仲裁'][i]);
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
  if(wasVetoed(r))add(box,'b',wrong(r.A)?'B 拦下 A 的误修':'B 误拒 A 的正确写出',wrong(r.A)?'':'bad');
  else if(r.guards.length)add(box,'b','B 有否决理由，A 原本就未写出。');
  add(box,'p','B 新增否决　'+labels(r.guards.map(explain)));
  for(const [key,scan] of [['B',r.scan],['C',r.finalScan]]){
   if(!scan)continue;
   add(box,'p',key+' 未改支路　已扫描 '+scan.scanned+' 项 · 告警 '+scan.alerts.length+' 条');
   for(const t of scan.alerts)add(box,'p',(t.site||'位置待核')+'　'+(t.block?'阻断':'提示')+' · '+explain(t.reason),t.block?'bad':'sub');
  }
  if(r.individual.length){
   add(box,'p','C 逐器件验收　'+r.individual.length+' 项','note');
   for(const t of r.individual)add(box,'p',t.site+'　'+(t.ok?'通过':'未通过')+' · '+explain(t.reason),t.ok?'':'bad');
  }
  if(r.sharedCount)add(box,'p','共享调用 '+r.sharedCount+' 次，已归至首次付费案。','sub');
  add(box,'p','C 审批　'+(r.arbitration.length?r.arbitration.length+' 项':'无审批项'),'note');
  for(const t of r.arbitration)add(box,'p',(t.site||'位置待核')+'　'+(t.cleared?'解除异议':'保留异议')+' · '+explain(t.reason),t.cleared?'':'bad');
  if(rescued(r,'B','C'))add(box,'b','C 救回 B 的误拒');
  if(same(r))add(box,'p','C 对 B 的同一副本进行审批。');
  else if(cExtra(r))add(box,'p','C 新增预览。');
  else if(r.B.preview&&r.C.preview)add(box,'p','C 重新生成了候选。');
  const a=r.audit;
  if(a.passives!==undefined&&a.measured!==undefined)add(box,'p','C 预览反事实测量　'+a.measured+' / '+a.passives+' 个无源器件');
  add(box,'p','C 否决理由　'+labels(r.barriers.map(explain)));
  add(box,'p','已验证前缀 '+r.priorSteps+' 步　·　器件约束 '+r.devices+' 项','sub');
  if(r.steps.length){
   const history=add(box,'details');add(history,'summary','逐步核验记录 · '+r.steps.length+' 步');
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
