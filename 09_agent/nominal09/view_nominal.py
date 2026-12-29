"""Offline audit browser for the de-identified board ledger."""
import argparse
import json
from pathlib import Path
from recount_nominal import recount

PAGE="""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>PCB · 器件标称核验与换序盲测</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f7f6;color:#183631;font:15px/1.6 "Microsoft YaHei",sans-serif}
main{width:min(1040px,94%);margin:28px auto 80px}header{background:#113834;color:#fff;padding:26px 30px;border-radius:16px}
h1{font-size:clamp(22px,4vw,32px);margin:4px 0}h2{font-size:19px;margin:25px 0 10px}
small,header p{color:#c2e7da;font-size:14px}header p{margin:4px 0}
.box,details{background:white;border:1px solid #d3e2df;border-radius:11px;overflow:hidden;margin-top:7px}
table{width:100%;border-collapse:collapse;text-align:right;font-size:14px;table-layout:fixed}
td,th{padding:8px 12px;border-bottom:1px solid #dde9e6}th{background:#deece8}td:first-child,th:first-child{text-align:left}
td:last-child{background:#f1faf5;color:#146043;font-weight:700}td span{display:block;color:#627871;font-size:12px;font-weight:400}
summary{padding:11px;cursor:pointer;display:flex;justify-content:space-between;align-items:center;gap:5px;flex-wrap:wrap}
summary b{font-size:14px}summary:hover{background:#f0faf8}
nav{display:flex;flex-wrap:wrap;gap:8px;padding:10px 0}
button,select,input{font:inherit;border:1px solid #afcac1;border-radius:7px;background:white;padding:7px;color:inherit;max-width:100%}
button{cursor:pointer;color:white;background:#155549}article{padding:10px 14px;background:#f7faf9;overflow-wrap:anywhere}
.tag{font-weight:700;color:#006a52}.warn{color:#aa351b}#extra{font-size:14px;color:#405c54}#search{width:155px}
@media(max-width:550px){main{margin-top:10px}td,th{padding:7px 4px;font-size:12px}header{padding:16px}td span{font-size:11px}summary{font-size:13px}}
</style><main><header><small>LCE-SpecGuard　/　09　·　12 个新工程</small><h1>器件标称核验与换序盲测</h1>
<p>三组共用规则首审与 Qwen3 4B 复审。A 单次互斥判断，B 再做随机换序，C 加入独立标称与厂家证据。</p>
<p id="fees"></p></header>
<div id="error" role="alert"></div><h2>同组对照</h2>
<nav><select id="group" aria-label="样本"><option value="main">主测</option><option value="residual">独立复检</option></select>
<select id="board" aria-label="工程"><option value="">全部工程</option></select>
<select id="focus" aria-label="分组"><option value="">全部副本</option>
<option value="flip">换序后有变化</option><option value="partial">标称未完全核定</option><option value="normal">正常板</option><option value="common">含同步错值</option><option value="strict">严格无模板</option>
<option value="triple">三故障</option><option value="local">局部修改</option>
<option value="fp">误报</option><option value="wrong">错误放行</option><option value="reject">误拒</option>
<option value="newrelease">新增放行</option><option value="intercept">拦截旧版误修</option><option value="overrule">新增误拒</option></select>
<input type="search" id="search" placeholder="位号或故障类型" aria-label="搜索"><button id="reset">重置</button></nav>
<div class="box"><table><thead><tr><th>当前筛选</th><th>A 单次</th><th>B 换序</th><th>C 标称</th></tr></thead><tbody id="body"></tbody></table></div>
<p id="extra">定位需要匹配故障类型、位号和相应焊盘。误拒分母为正确送验副本，误修分母为全部放行副本。横线表示分母为零。<br>36 条历史回放、采购 BOM 专项另见项目报告。整板实验判决不用于直接投产。</p>
<h2 id="count"></h2><div id="list"></div></main>
<script>
const data=__DATA__, rows=data.rows, id=k=>document.getElementById(k),arms=['A','B','C'];
const esc=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const arr=s=>esc(s.join(' · ')||'无'), v=k=>id(k).value;
const filters={flip:r=>data.votes[r.reviews.C]?.changes?.length,partial:r=>r.untouched&&!r.untouched.complete,normal:r=>!r.truth.length,common:r=>r.commonFault,strict:r=>r.templateFree,triple:r=>r.truth.length===3,
local:r=>r.local.length,fp:r=>!r.truth.length&&r.C.sites.length,wrong:r=>r.C.written&&!r.C.ok,
reject:r=>r.C.correct&&!r.C.written,newrelease:r=>r.C.written&&!r.A.written,
intercept:r=>r.A.written&&!r.A.ok&&!r.C.written,overrule:r=>r.A.ok&&r.C.correct&&!r.C.written};
function label(a){return a.ok?'整板成功':a.written?'错误放行':a.correct?'误拒':a.offered?'拦截错误候选':a.preview?'仅预览':'未送验'}
function expand(r){
const record=data.votes[r.reviews.C], review=record?(record.changes?arr(record.changes):'无有效对照'):'未送审';
const rows=r.untouched?.states||{}, dict={unreadable:'待核连通或标称',corroborated:'通道旁证',outlier:'通道偏离',match:'有直接证据',unknown:'缺少定值依据',conflict:'证据冲突',mismatch:'独立标称不符'};
const list=Object.entries(rows).map(([name,state])=>name+' '+(dict[state]||state));
return '<p><b>换序后判断变化</b>　'+review+'</p>'+(r.untouched?'<p><b>未修改器件</b>　'+arr(list)+'</p>':'')+arms.map(k=>{let a=r[k];return '<p><b>'+k+'　'+label(a)+'</b>　报点 '+arr(a.sites)+'<br>拦截原因 '+arr(a.reasons)+'<br>逐项证据 '+arr(a.notes.map(n=>n.site+' '+(n.cleared?'已排除':'待核')+' '+n.reason))+'</p>'}).join('')}
function refresh(){
 let g=v('group'),q=v('search').trim().toLowerCase(), sample=rows.filter(r=>r.group===g&&(!v('board')||r.board===v('board'))&&
 (!v('focus')||filters[v('focus')](r))&&[r.id,r.kind,...r.truth,...r.C.sites].join(' ').toLowerCase().includes(q));
 const n=sample.length,bad=sample.filter(r=>r.truth.length),m=bad.length;
 const tbl=arms.map(k=>{
 const s=f=>sample.reduce((a,r)=>a+Number(f(r[k],r)),0),hits=(a,r)=>r.truth.filter(t=>a.sites.includes(t)).length;
 const fp=s((a,r)=>!r.truth.length&&!!a.sites.length),found=s((a,r)=>!!r.truth.length&&!!a.sites.length),write=s(a=>a.written),ok=s(a=>a.ok);
 return [[found+n-m-fp,n],[fp,n-m],[found,m],[s(hits),s((a,r)=>r.truth.length)],[s(hits),s(a=>a.sites.length)],
 [s(a=>a.correct&&!a.written),s(a=>a.correct)],[write-ok,write],[ok,m],[s(a=>a.previewOK&&a.preview),s(a=>a.preview)]]});
 id('body').innerHTML=['板级准确率','正常误报率','缺陷检出率',g==='main'?'故障定位率':'残留检出率','报点精确率','误拒率','误修率','整板修复率','预览等价率'].map((t,i)=>'<tr><td>'+t+'</td>'+tbl.map(col=>{let [a,b]=col[i];return '<td>'+(b?(100*a/b).toFixed(2)+'%':'—')+'<span>'+a+' / '+b+'</span></td>'}).join('')+'</tr>').join('');
 id('count').textContent='逐案复查 · '+n+' 份副本';
 id('list').innerHTML=sample.map((r,i)=>'<details data-i="'+i+'"><summary><b>'+esc(r.board)+'　'+esc(r.kind)+'</b><span>'+arr(r.truth)+'</span><span class="'+(r.C.written&&!r.C.ok||r.C.correct&&!r.C.ok?'warn':'tag')+'">'+label(r.C)+'</span></summary><article></article></details>').join('')||'没有匹配的副本';
 id('list').querySelectorAll('details').forEach(x=>x.ontoggle=()=>{if(x.open)x.querySelector('article').innerHTML=expand(sample[x.dataset.i])})
}
try{
 id('fees').textContent='本机二审 '+Object.keys(data.votes).length+' 条去重投影　·　判断一致 '+data.order.stable+' / '+data.order.comparable+' 个器件　·　独立复检含待核项';
 [...new Set(rows.map(r=>r.board))].sort().forEach(b=>id('board').add(new Option(b,b)));
 ['group','board','focus'].forEach(k=>id(k).onchange=refresh);id('search').oninput=refresh;
 id('reset').onclick=()=>{['group','board','focus'].forEach(k=>id(k).selectedIndex=0);id('search').value='';refresh()};refresh()
}catch(e){id('error').textContent=e.message}
</script></html>"""


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    opts=parser.parse_args()
    report=json.loads(Path(__file__).with_name("report.json").read_bytes())
    recount(report)
    body=json.dumps(report,ensure_ascii=False,separators=(",",":")).replace("<","\\u003c")
    with opts.output.open("x",encoding="utf8") as f:
        f.write(PAGE.replace("__DATA__",body))
