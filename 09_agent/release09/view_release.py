"""Build an offline audit dashboard. Every filter recomputes counts from public rows."""
from pathlib import Path
import json
import argparse
from recount_release import check


PAGE = """<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'none'">
<title>SpecGuard · 整板放行复核</title>
<style>
*{box-sizing:border-box}body{background:#f1f4f5;color:#152d3a;margin:0;font:15px/1.58 system-ui,'Microsoft YaHei',sans-serif}main{width:min(1180px,94%);margin:24px auto 54px}
header{background:#102e42;padding:30px 32px;color:#fff;border-radius:20px;position:relative;overflow:hidden}
header>svg{position:absolute;width:350px;right:0;top:0;opacity:.58}header div,header h1,header p{position:relative}
header div{color:#8be3ca;font:13px ui-monospace,monospace;letter-spacing:2px}
h1{margin:12px 0 6px;font-size:clamp(23px,4vw,34px);line-height:1.25}h2{font-size:19px;margin:0 0 12px}
p{margin:6px 0}small,.note{font-size:13px;color:#496371}header small{color:#cee7f3}section,article{border:1px solid #dae4e7;border-radius:16px;background:white;padding:20px 22px;margin-top:14px;min-width:0}
.controls{display:grid;grid-template-columns:1fr .8fr 1fr 1.3fr 1.2fr auto;gap:12px;align-items:end}
label{display:block;color:#415966;font-size:13px;min-width:0}select,input,button{font:inherit;width:100%;min-width:0;background:white;border:1px solid #bbccd2;border-radius:9px;height:40px;padding:6px 10px;color:#173344;margin-top:5px}
button{background:#006857;color:white;cursor:pointer;border:0;font-size:14px;padding-inline:18px}button:hover{background:#005343}
:focus-visible{outline:3px solid #df873a;outline-offset:2px}#scope{margin-top:14px;padding:9px 12px;background:#e8f6f1;border-radius:8px;color:#005b4d}
.cols{display:grid;grid-template-columns:2.15fr 1fr;gap:14px}article{padding:18px 20px}
.figure{display:block;font-size:26px;font-weight:710;margin:0;font-variant-numeric:tabular-nums;color:#11655e}
.pair{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}.pair article{border-top:3px solid #2a8877}
.scroll{overflow:auto;max-width:100%}table{border-collapse:collapse;width:100%;font-size:14px;font-variant-numeric:tabular-nums}th,td{text-align:right;white-space:nowrap;border-bottom:1px solid #e8edef;padding:10px 8px}
th{font-size:13px;color:#4c6470}td:first-child,th:first-child{text-align:left;padding-left:0}td strong{display:block}td small{display:block;font-size:12px}
td:nth-child(4){background:#f1f8f6;color:#075f54}.up{color:#087861}.bad{color:#aa422e}aside{padding:12px;border-radius:10px;background:#f3f6fa;margin-top:12px}
summary{padding:10px 0;cursor:pointer;overflow-wrap:anywhere}details{border-bottom:1px solid #e1e8eb}details p{padding-left:14px;overflow-wrap:anywhere;font-size:14px}
.tag{display:inline-block;border-radius:5px;padding:1px 7px;font-size:13px;font-weight:550;background:#f1f4f5;margin-right:8px}
.end{margin-top:18px;overflow-wrap:anywhere;color:#516672;font-size:12px}
#list{max-height:560px;overflow:auto}#error{color:#a32a2a}h2 span{font-size:14px;color:#427069}
@media(max-width:900px){.controls{grid-template-columns:repeat(3,1fr)}.cols{grid-template-columns:1fr}header>svg{opacity:.18}}
@media(max-width:630px){main{margin-top:10px}.controls{grid-template-columns:repeat(2,1fr)}.pair{grid-template-columns:1fr;gap:0}section,header,article{padding:15px}
table{font-size:13px}th,td{padding:8px 5px}td:first-child,th:first-child{position:sticky;left:0;background:white}td small{font-size:11px}.figure{font-size:23px}summary{font-size:14px}header div{letter-spacing:1px}}
</style>
<main>
<header><svg viewBox="0 0 360 200" fill="none" stroke="#76d8ba" stroke-width="2"><path d="M360 22H241l-65 65H95m265-42H250l-66 66H81m279-39h-86l-66 66H62m298-41h-64l-73 73H90"/><g stroke-width="4"><circle cx="88" cy="87" r="6"/><circle cx="74" cy="111" r="6"/><circle cx="55" cy="138" r="6"/><circle cx="83" cy="170" r="6"/></g></svg>
<div>LCE-SPECGUARD / RELEASE 09</div><h1>从器件告警到整板放行</h1>
<p>12 个新工程 · 240 份主测 · 48 份独立复检</p><small id="fees"></small></header>
<div id="error" role="alert"></div>
<section><div class="controls">
<label>评测组<select id="group"><option value="main">主测</option><option value="residual">残留复检</option></select></label>
<label>项目<select id="board"><option value="">全部项目</option></select></label>
<label>故障类型<select id="kind"><option value="">全部类型</option></select></label>
<label>重点范围<select id="focus"><option value="">全部副本</option><option value="normal">正常对照</option><option value="fp">新版误报</option><option value="miss">新版漏报</option><option value="common">同步错值</option><option value="lost">含双端缺件</option><option value="strict">严格无模板</option><option value="triple">三故障</option><option value="local">局部留存</option><option value="newrelease">新增放行</option><option value="rejected">正确候选误拒</option><option value="wrong">错误放行</option></select></label>
<label>位号或副本号<input id="search" autocomplete="off" placeholder="例如 R1"></label><button id="reset">重置</button>
</div><div id="scope" aria-live="polite"></div></section>
<div class="pair" id="cards"></div>
<div class="cols"><article><h2>同组比较 <span>变化为 C 减 A</span></h2>
<div class="scroll"><table><thead><tr><th>指标</th><th>A 上轮</th><th>B 告警校正</th><th>C 完整版</th><th>百分点</th></tr></thead><tbody id="body"></tbody></table></div>
<p class="note">误拒按正确且已送验的候选计。误修按实际整板放行副本计，遗漏其他故障也计入。横线表示无分母。复检仅命中具体残留才算成功。</p></article>
<article><h2>放行前后</h2><div id="events"></div><aside>局部副本可包含部分修复。只有完整写出且重读后与原件电气等价，才计入端到端成功。</aside>
<p class="note">A 复现上一版放行规则。B 沿用 A 的候选并区分告警和建议。C 加入单侧料号、跨器件共识、缺件预览与独立局部回读。</p></article></div>
<section><h2>逐案核对 <span id="count"></span></h2><p class="note">展开查看位号、处理动作和未放行原因。系统诊断标签按原始记录保留。</p><div id="list"></div></section>
<section><h2>专项与原生验收 <span>独立记分，不随主测筛选变化</span></h2><div id="extra"></div></section>
<p id="seal" class="end"></p></main>
<script id="data" type="application/json">__PAYLOAD__</script>
<script>
const $=id=>document.getElementById(id),data=JSON.parse($('data').textContent),all=data.rows;
window.onerror=msg=>{$('error').textContent=String(msg)};
const sum=(v,f)=>v.reduce((n,r)=>n+Number(f(r)),0),ratio=(a,b)=>b?100*a/b:null;
const el=(tag,t,cl)=>{const e=document.createElement(tag);e.textContent=t;if(cl)e.className=cl;return e};
const labels={clean:'正常',notation:'等价记法',order:'对象重排',lost:'缺件',open:'断路',common:'同步错值',value:'单侧错值'};
const kind=k=>k.split('-').map(x=>labels[x]||x).join(' + ');
const allFound=(x,k)=>x.truth.length>0&&x.truth.every(t=>x[k].sites.includes(t));
const code=x=>x.C.written?(x.C.ok?'完整恢复':'错误放行'):x.C.correct?'正确候选误拒':x.C.preview?'待审核预览':x.C.sites.length?'仅告警':'无告警';
const focus={normal:x=>!x.truth.length,fp:x=>!x.truth.length&&x.C.sites.length,miss:x=>x.truth.length&&!x.C.sites.length,
common:x=>x.commonFault,lost:x=>x.truth.some(t=>t.startsWith('lost:')),strict:x=>x.templateFree,triple:x=>x.truth.length===3,
local:x=>x.local.length,newrelease:x=>!x.A.written&&x.C.written,rejected:x=>x.C.correct&&!x.C.written,wrong:x=>x.C.written&&!x.C.ok};
function options(id,items,render){for(let k of new Set(items.sort())){$(id).add(new Option(render(k),k))}}
options('board',all.map(r=>r.board),x=>x);options('kind',all.map(r=>r.kind),kind);
$('fees').textContent=data.model+' · '+data.effort+' · '+data.fees.calls+' 次有效调用 · $'+data.fees.usd;
$('seal').textContent='决策封存 SHA-256  '+data.seal;
function row(title,calc,bad=false){
const tr=el('tr','');tr.append(el('td',title));
const val=['A','B','C'].map(k=>{let [n,d]=calc(k),r=ratio(n,d),td=el('td','');
td.append(el('strong',r===null?'—':r.toFixed(2)+'%'),el('small',n+' / '+d));tr.append(td);return r});
let diff=val[0]===null||val[2]===null?null:val[2]-val[0];
tr.append(el('td',diff===null?'—':(diff>0?'+':'')+diff.toFixed(2),diff&&((diff<0)===bad?'up':'bad')));$('body').append(tr)}
function render(){
 const group=$('group').value,entity=$('board').value,mode=$('kind').value,f=focus[$('focus').value],q=$('search').value.trim().toLowerCase();
 let rows=all.filter(x=>x.group===group&&(!entity||x.board===entity)&&(!mode||mode===x.kind)&&(!f||f(x))&&
 (!q||[x.id,...x.truth,...x.edits,...x.A.sites,...x.B.sites,...x.C.sites].join(' ').toLowerCase().includes(q)));
 const n=rows.length,bad=rows.filter(r=>r.truth.length),good=rows.filter(r=>!r.truth.length),pts=sum(bad,x=>x.truth.length);
 $('scope').textContent=[new Set(rows.map(x=>x.board)).size+' 个工程',n+' 份副本',good.length+' 份正常',bad.length+' 份故障',pts+' 个注入点'].join('　·　');
 $('cards').replaceChildren();$('body').replaceChildren();$('events').replaceChildren();$('list').replaceChildren();
 const hits=k=>sum(rows,r=>r.truth.filter(t=>r[k].sites.includes(t)).length);
 const count=(k,t)=>sum(rows,x=>x[k][t]);
 for(let [title,score,note] of [
 ['正式告警命中位置',hits('C')+' / '+pts,'共报告 '+sum(rows,x=>x.C.sites.length)+' 个位置'],
 ['经逆验的局部动作',sum(rows,x=>x.localHits.length)+' / '+sum(rows,x=>x.local.length),'在 '+sum(rows,x=>!!x.local.length)+' 份副本保留局部修改'],
 ['整板完整恢复',count('C','ok')+' / '+bad.length,'实际放行 '+count('C','written')+' 份']]){
 let a=el('article','');a.append(el('small',title),el('strong',score,'figure'),el('span',note,'note'));$('cards').append(a)}
 row('准确率',k=>[sum(rows,r=>!!r.truth.length===!!r[k].sites.length),n]);
 row('正常误报率',k=>[sum(good,r=>!!r[k].sites.length),good.length],true);
 row('故障检出率',k=>[sum(bad,r=>!!r[k].sites.length),bad.length]);
 row('故障点定位率',k=>[hits(k),pts]);row('报点精确率',k=>[hits(k),sum(rows,r=>r[k].sites.length)]);
 row(group==='main'?'全部故障定位':'残留检出率',k=>[sum(bad,x=>allFound(x,k)),bad.length]);
 row('误拒率',k=>[sum(rows,x=>x[k].correct&&!x[k].written),count(k,'correct')],true);
 row('误修率',k=>[count(k,'written')-count(k,'ok'),count(k,'written')],true);
 row('端到端成功率',k=>[count(k,'ok'),bad.length]);
 for(let [a,b] of [['已生成预览',count('C','preview')],['正确预览未送验',sum(bad,x=>x.C.previewOK&&!x.C.offered)],
 ['正确候选送验',count('C','correct')],['只在 C 放行的正确恢复（相对 A）',sum(rows,x=>x.C.ok&&!x.A.written)],
 ['整板误修',count('C','written')-count('C','ok')],['仅作为建议的位号数',sum(rows,x=>x.remainingAdvice.length)]]){
 const p=el('p',a+'　');p.append(el('b',String(b)));$('events').append(p)}
 $('count').textContent=n+' 份';if(!n)$('list').append(el('p','没有匹配的副本'));
 const show=x=>x.length?x.join(' · '):'无';
 for(let x of rows){const d=el('details',''),h=el('summary','');
 h.append(el('b',code(x),'tag'),el('span',x.board+'　'+kind(x.kind)+'　'),el('small',x.id));d.append(h);
 for(let [t,v] of [['注入',x.truth],['A 报警',x.A.sites],['B 报警',x.B.sites],['C 报警',x.C.sites],
 ['复核建议',x.remainingAdvice],['候选动作',x.edits],['局部保留',x.local],['放行阻断',x.C.reasons]]){
 const p=el('p','');p.append(el('b',t+'　'),el('span',show(v)));d.append(p)}$('list').append(d)}
}
for(let k of ['board','kind','group','focus'])$(k).onchange=render;$('search').oninput=render;
$('reset').onclick=()=>{for(let k of ['board','kind','focus','search'])$(k).value='';$('group').value='main';render()};
for(let msg of data.appendix)$('extra').append(el('p',msg));
render();
</script></html>"""


def build(source,output):
    data=json.loads(source.read_bytes())
    check(data)
    parent=source.parent
    extra=[]
    if (parent/"orders.json").is_file():
        z=json.loads((parent/"orders.json").read_bytes())
        for key,title in (("natural","主组原生料号字段"),("constructed","补入模拟供料字段")):
            t=z[key]["wrong"]
            extra.append(f'{title} · {t["projects"]} 个工程，{t["positions"]} 个位号，高低同步错值的双图预览正确 {t["restored"]}/{t["cases"]}。')
    if (parent/"positive.json").is_file():
        t=json.loads((parent/"positive.json").read_bytes())["summary"]["wrong"]
        extra.append(f'独立料号专项 · {t["projects"]} 个工程，{t["positions"]} 个位号。预览恢复 {t["matched"]}/{t["cases"]}，其中 {t["eligible"]} 份达到单件改值证据要求。')
    if (parent/"native"/"summary.json").is_file():
        t=json.loads((parent/"native"/"summary.json").read_bytes())
        sessions=sum(t["completedSessions"].values())
        extra.append(f'嘉立创 EDA · {t["reusedPublicDesigns"]} 个历史设计，{sessions} 次实际会话。三处连接错误完成恢复，故意漏写触发选择性回滚。另两块板仅验证已知标称写入和恢复。')
    if (parent/"intervention.json").is_file():
        from decimal import Decimal
        paired=json.loads((parent/"intervention.json").read_bytes())
        raw,sim=[paired["summary"][k]["C"] for k in ("natural","simulated")]
        total=Decimal(paired["fees"]["usd"])+Decimal(data["fees"]["usd"])
        extra.append(f'同一专项板配对复测 · 原字段完整修复 {raw["repaired"]}/{raw["faults"]}，补模拟厂家名后 {sim["repaired"]}/{sim["faults"]}。这组复测另有 {paired["fees"]["calls"]} 次调用，费用 ${paired["fees"]["usd"]}。含主试验合计 ${total}。')
    data["appendix"]=extra
    text=json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(",",":")).replace("<","\\u003c")
    with output.open("x",encoding="utf8",newline="\n") as f:
        f.write(PAGE.replace("__PAYLOAD__",text))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("output",type=Path)
    args=cli.parse_args()
    build(args.source,args.output)
