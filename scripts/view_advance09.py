"""Create a local, stand-alone Chinese dashboard from the public advance09 case ledger."""
import argparse
import json
import sys
from pathlib import Path

STUDY = Path(__file__).resolve().parents[1]/"09_agent"/"advance09"
sys.path.insert(0, str(STUDY))
from advance_recount import verify

PAGE = r"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>PCB · 跨页缺件重建与整板验收</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f7f6;color:#183631;font:15px/1.6 "Microsoft YaHei",sans-serif}
main{width:min(1040px,94%);margin:28px auto 80px}header{background:#102c37;color:#fff;padding:26px 30px;border-radius:16px}
h1{font-size:clamp(22px,4vw,32px);margin:4px 0}h2{font-size:19px;margin:25px 0 10px}
small,header p{color:#c2e7da;font-size:14px}header p{margin:4px 0}
.box,details{background:white;border:1px solid #d3e2df;border-radius:11px;overflow:hidden;margin-top:7px}
table{width:100%;border-collapse:collapse;text-align:right;font-size:14px;table-layout:fixed}
td,th{padding:5px 12px;border-bottom:1px solid #dde9e6}th{background:#e5edf0}td:first-child,th:first-child{text-align:left}
td:last-child{background:#e7f8f2;color:#146043;font-weight:700}td{font-variant-numeric:tabular-nums}td span{display:block;color:#627871;font-size:12px;font-weight:400}
summary{padding:11px;cursor:pointer;display:flex;justify-content:space-between;align-items:center;gap:5px;flex-wrap:wrap}
summary b{font-size:14px}summary:hover{background:#f0faf8}
nav{display:flex;flex-wrap:wrap;gap:8px;padding:10px 0}
button,select,input{font:inherit;border:1px solid #afcac1;border-radius:7px;background:white;padding:7px;color:inherit;max-width:100%}
button{cursor:pointer;color:white;background:#155549}article{padding:10px 14px;background:#f7faf9;overflow-wrap:anywhere}
.tag{font-weight:700;color:#006a52}.warn{color:#aa351b}#extra{font-size:14px;color:#405c54}#search{width:155px}
@media(max-width:550px){main{margin-top:10px}td,th{padding:7px 4px;font-size:12px}header{padding:16px}td span{font-size:11px}summary{font-size:13px}}
</style><main><header><small>LCE-SpecGuard　/　09　·　12 个新工程</small><h1>跨页缺件重建与整板验收</h1>
<p>A 沿用上轮拦截策略。B 和 C 使用同一份新候选，C 加验未改器件、装配身份和位置证据。</p><p id="fees"></p></header>
<div id="error" role="alert"></div><h2>同组对照</h2>
<nav><select id="group" aria-label="样本"><option value="main">主测</option><option value="residual">独立复检</option></select>
<select id="board" aria-label="工程"><option value="">全部工程</option></select>
<select id="focus" aria-label="分组"><option value="">全部副本</option>
<option value="flip">新增局部同步修复</option><option value="partial">局部修对，整板未通过</option><option value="normal">正常板</option><option value="common">含同步错值</option><option value="strict">严格无模板</option>
<option value="triple">三故障</option><option value="multi">多页设计</option><option value="literal">特殊标称复核</option><option value="sim">隐藏属性已恢复</option><option value="cal">贴片校准通过</option><option value="local">局部修改</option>
<option value="fp">误报</option><option value="wrong">错误放行</option><option value="reject">误拒</option>
<option value="newrelease">新增放行</option><option value="intercept">C 拦截 A 误修</option><option value="overrule">新增误拒</option></select>
<input type="search" id="search" placeholder="位号或故障类型" aria-label="搜索"><button id="reset">重置</button></nav>
<div class="box"><table><thead><tr><th>当前筛选</th><th>A 旧版拦截</th><th>B 基础验收</th><th>C 严格验收</th></tr></thead><tbody id="body"></tbody></table></div>
<p id="extra">定位需要匹配故障类型、位号和相应焊盘。误拒分母为正确送验副本，误修分母为全部放行副本。横线表示分母为零。<br>同步错值恢复按局部位点计。缺件恢复核对标称、几何和网络。同步随整板通过要求该位点修对且整板验收成功。放行只写入试验副本。</p>
<h2 id="count"></h2><div id="list"></div></main>
<script>
const data=__DATA__, rows=data.rows, id=k=>document.getElementById(k),arms=['A','B','C'];
const esc=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const arr=s=>esc(s.join(' · ')||'无'), v=k=>id(k).value;
const filters={flip:r=>r.B.commonPreview>r.A.commonPreview,partial:r=>r.C.hits.length&&!r.C.ok,normal:r=>!r.truth.length,common:r=>r.commonFault,strict:r=>r.templateFree,triple:r=>r.truth.length===3,
multi:r=>r.sheets>1,literal:r=>r.C.literal>0,sim:r=>r.C.simulation==="semantic",cal:r=>r.C.calibration==="strong",local:r=>r.C.edits.length,fp:r=>!r.truth.length&&r.C.sites.length,wrong:r=>r.C.written&&!r.C.ok,
reject:r=>r.C.correct&&!r.C.written,newrelease:r=>r.C.written&&!r.A.written,
intercept:r=>r.A.written&&!r.A.ok&&!r.C.written,overrule:r=>r.A.ok&&r.C.correct&&!r.C.written};
function label(a){return a.ok?'整板成功':a.written?'错误放行':a.correct?'误拒':a.offered?'拦截错误候选':a.preview?'仅预览':'未送验'}
function expand(r){
const reason={'unresolved findings':'存在残留报警','no independent value':'缺少独立标称依据','unverified hidden text pose':'隐藏属性位置待确认','uncalibrated placement':'坐标未校准','unverified simulation option':'仿真属性待复核','uncertified geometry':'几何证据不足','rollback':'修复回滚','unsupported target':'编辑对象未核实','strong':'已校准','weak':'证据不足','ignored':'未使用','absent pose':'无记录','inconsistent':'冲突','legacy':'旧版本','semantic':'已恢复属性值','unconfirmed':'未核准','none':'无新增','not rebuilt':'未重建','open':'断路','common':'同步错值','value':'单侧错值','lost':'双端缺件','matched':'已核准','conflict':'证据冲突','pin disagreement':'接点冲突','unknown':'无标称依据','dnp':'不装配','absent':'清单无有效装配','other':'其他器件','unreadable':'标称无法解析','mismatch':'标称不符','split':'双图异值','missing':'仍缺件','outstanding alarms':'仍有报警','failed transaction':'阶段核验未通过','weak geometry':'几何证据不足','unresolved BOM population':'清单存在未匹配器件','single':'单域缺失','no joint geometry':'缺少双图几何证据','ambiguous binding':'多解','unsupported or conflicting assembly row':'装配证据不足或冲突','unsupported sheet count':'多页未自动重建','assembly and joint geometry':'装配和几何吻合'};
const tr=x=>reason[x]||x;
return '<p>盲号　'+esc(r.id)+'　·　'+r.sheets+' 页　·　'+(r.templateFree?'严格无模板':'常规分组')+'</p>'+arms.map(k=>{const a=r[k],c=a.coverage;
return '<p><b>'+k+'　'+label(a)+'</b><br>定位　'+arr(a.sites)+'<br>已改　'+arr(a.edits)+'　　修对　'+arr(a.hits)+'<br>拦截原因　'+arr(a.reasons.map(tr))+(a.geometryReason?'<br>缺件　'+esc(tr(a.geometryReason))+(a.usedPlacement?'，使用已校准坐标':''):'')+(k==='A'?'':'<br>贴片坐标　'+esc(tr(a.calibration==='absent'?'absent pose':a.calibration))+'　隐藏字段　'+esc(tr(a.simulation))+'　特殊标称　'+a.literal+' 处')+'<br>复扫　'+c.pins+' 个接点，'+c.passives+' 个电阻电容位号，BOM 定值 '+c.numeric+' 个<br>'+arr(Object.entries(c.states).map(([s,n])=>tr(s)+' '+n))+'</p>'}).join('')}
function refresh(){
 let g=v('group'),q=v('search').trim().toLowerCase(), sample=rows.filter(r=>r.group===g&&(!v('board')||r.board===v('board'))&&
 (!v('focus')||filters[v('focus')](r))&&[r.id,r.kind,...r.truth,...r.C.sites].join(' ').toLowerCase().includes(q));
 const n=sample.length,bad=sample.filter(r=>r.truth.length),m=bad.length;
 const tbl=arms.map(k=>{
 const s=f=>sample.reduce((a,r)=>a+Number(f(r[k],r)),0),hits=(a,r)=>r.truth.filter(t=>a.sites.includes(t)).length;
 const fp=s((a,r)=>!r.truth.length&&!!a.sites.length),found=s((a,r)=>!!r.truth.length&&!!a.sites.length),write=s(a=>a.written),ok=s(a=>a.ok);
 return [[found+n-m-fp,n],[fp,n-m],[found,m],[s(hits),s((a,r)=>r.truth.length)],[s(hits),s(a=>a.sites.length)],
 [s(a=>a.correct&&!a.written),s(a=>a.correct)],[write-ok,write],[ok,m],[s(a=>a.commonPreview),s((a,r)=>r.commonFault)],[s(a=>a.rebuilt),s((a,r)=>r.truth.some(t=>t.startsWith("lost:")))],[s(a=>a.hits.length),s(a=>a.edits.length)],[s(a=>a.ok?a.commonPreview:0),s((a,r)=>r.commonFault)]]});
 id('body').innerHTML=['板级准确率','正常误报率','缺陷检出率',g==='main'?'故障定位率':'残留检出率','报点精确率','误拒率','误修率','整板修复率','同步错值恢复','缺件恢复','局部修改正确率','同步随整板通过'].map((t,i)=>'<tr><td>'+t+'</td>'+tbl.map(col=>{let [a,b]=col[i];return '<td>'+(b?(100*a/b).toFixed(2)+'%':'—')+'<span>'+a+' / '+b+'</span></td>'}).join('')+'</tr>').join('');
 id('count').textContent='逐案复查 · '+n+' 份副本';
 id('list').innerHTML=sample.map((r,i)=>'<details data-i="'+i+'"><summary><b>'+esc(r.board)+'　'+esc(r.kind)+'</b><span>'+arr(r.truth)+'</span><span class="'+(r.C.written&&!r.C.ok||r.C.correct&&!r.C.ok?'warn':'tag')+'">'+label(r.C)+'</span></summary><article></article></details>').join('')||'没有匹配的副本';
 id('list').querySelectorAll('details').forEach(x=>x.ontoggle=()=>{if(x.open)x.querySelector('article').innerHTML=expand(sample[x.dataset.i])})
}
try{
 id('fees').textContent='12 份装配清单 · '+data.placements+' 份贴片坐标表 · 240 份主测 · 48 份复检 · 规则与装配证据，GPT 因额度耗尽未参与';
 [...new Set(rows.map(r=>r.board))].sort().forEach(b=>id('board').add(new Option(b,b)));
 ['group','board','focus'].forEach(k=>id(k).onchange=refresh);id('search').oninput=refresh;
 id('reset').onclick=()=>{['group','board','focus'].forEach(k=>id(k).selectedIndex=0);id('search').value='';refresh()};refresh()
}catch(e){id('error').textContent=e.message}
</script></html>"""


def render(path):
    verify(STUDY/"report.json")
    data = json.loads((STUDY/"report.json").read_bytes())
    tables = sum(len(v["placements"]) for v in data["contracts"].values())
    body = json.dumps({"rows": data["rows"], "placements": tables}, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    with path.open("x", encoding="utf-8") as f:
        f.write(PAGE.replace("__DATA__", body))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    render(parser.parse_args().output)
