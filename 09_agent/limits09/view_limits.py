"""Self-contained report. Input is the public, verified ledger only."""
from pathlib import Path
import argparse
import json
from limit_score import verify_report

PAGE="""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name=viewport content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>设计参数与独立验收 · 盲测复核</title>
<style>
*{box-sizing:border-box}body{background:#f4f5f0;color:#202f32;font:15px/1.62 'Microsoft YaHei',sans-serif;margin:0}
main{width:min(1120px,94%);margin:24px auto}header{background:#122e32;color:white;padding:26px 30px;border-radius:15px}
small{font:13px/1.5 Consolas,monospace;letter-spacing:1px;color:#9ce1c4}h1{font-size:clamp(22px,4vw,32px);line-height:1.25;margin:10px 0}
nav,section,details{background:white;border:1px solid #d9e0d8;border-radius:12px;padding:15px;margin:12px 0}
nav{display:flex;gap:9px;flex-wrap:wrap;align-items:center}select,button{font:inherit;padding:7px;border:1px solid #89b3a6;border-radius:6px;color:#13483f;background:white;max-width:100%}
button{background:#174a44;color:white;cursor:pointer}aside{margin-left:auto;color:#325d5c;font-weight:bold}
#metrics{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
#metrics:has(article:nth-child(4):last-child){grid-template-columns:repeat(auto-fit,minmax(min(225px,46%),1fr))}
article{background:white;border-radius:10px;padding:16px;border:1px solid #d9e0d8}
strong{display:block;font-size:24px;color:#075747;margin-top:6px;font-variant-numeric:tabular-nums}
i{font-style:normal;color:#607272;font-size:14px}h2{font-size:19px}p{margin:6px 0}
details{margin:6px 0;padding:10px 14px;overflow-wrap:anywhere}summary{cursor:pointer}b{color:#075747}.bad{color:#ad3823}
@media(max-width:650px){main{margin:10px auto}header{padding:18px}#metrics{grid-template-columns:1fr 1fr;gap:6px}article{padding:11px}strong{font-size:21px}aside{width:100%}i{font-size:13px}select{flex:1 1 44%}}
.compare{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(250px,100%),1fr));gap:10px;margin:12px 0}
.compare article{padding:12px;background:#f5f8f7}.compare article:last-child{background:#e3f2ec;border-color:#a3cec2}
.compare p{font-variant-numeric:tabular-nums;margin:2px 0}nav{gap:7px}header{background:#103c42}
</style>
<main><header><small>LCE-SpecGuard　 /　 LIMITS 09</small>
<h1>设计参数与独立验收</h1>12 个新工程 · 12 处无模板位置 · 240 份主测 · 48 份复检 · GPT-6.2 Sol + ngspice
<br>有回执的费用 <span id="bill"></span> · 同板副本相关，原生验证另计。</header>
<nav><select id="group" aria-label="评测组"><option value="main">主测</option><option value="residual">残留复检</option></select>
<select id="board" aria-label="工程"><option value="">全部工程</option></select>
<select id="focus" aria-label="分组"><option value="">全部类型</option><option value="missing">双端缺件</option>
<option value="templateFree">最严无模板</option><option value="dissent">二审异议</option><option value="declined">初步放行判据误拒</option><option value="rescued">C 版仲裁挽回</option><option value="leak">C 版新增误放</option><option value="noPeer">无同类参照</option><option value="strictPeer">再限无同种同封装</option><option value="noClass">无同种同网络大类</option><option value="rolled">逐项回滚</option><option value="partial">保留部分预览</option><option value="unique">非重复缺件</option><option value="generic">非重复且原解析未识别定值</option>
<option value="held">缺件扫描拦截</option><option value="saved">避免旧版误修</option><option value="false">C 版正常板误报</option><option value="disputed">同步错值证据不足</option><option value="common">同步错值</option><option value="multi">多故障</option><option value="triple">三故障联合</option><option value="single3">缺件 + 单侧错值 + 断路</option><option value="common3">缺件 + 同步错值 + 断路</option><option value="physical">有工况仿真</option><option value="bad">C 版误修</option><option value="normal">正常对照</option></select>
<button id="reset">重置</button><aside id="count"></aside></nav>
<div id="metrics"></div><section id="note"></section><h2>逐份结果　<i>点击展开详情</i></h2>
<div id="cases"></div></main>
<script>
const rows=__ROWS__, $=id=>document.getElementById(id), sum=(a,f)=>a.reduce((n,r)=>n+f(r),0);
$('bill').textContent='$'+sum(rows,r=>Number(r.bill)).toFixed(6);
$('focus').add(new Option('修正仲裁改变决策','changed'));
$('focus').add(new Option('有数值约束','bounded'));
$('focus').add(new Option('独立验收否决','veto'));
for(const b of [...new Set(rows.map(r=>r.board))].sort())$('board').add(new Option(b,b));
const type={lost:'双端缺件',open:'缺接点',value:'单侧错值',common:'同步错值',clean:'原样或已恢复',order:'顺序变体',notation:'同值改写'};
function add(parent,tag,t,cls){let x=document.createElement(tag);x.textContent=t;if(cls)x.className=cls;parent.append(x);return x}
const ratio=(a,b)=>b?(100*a/b).toFixed(1)+'% ('+a+'/'+b+')':'—';
function report(){
 const test=$('group').value==='main',base=test?'old':'probe',now=test?'new':'recheck';
 const selected=rows.filter(r=>r.group===$('group').value&&(!$('board').value||r.board===$('board').value)&&
 ({'':true,changed:r.patched!==r.control.written,bounded:Object.values(r.parameters).some(t=>t.modes.length),veto:!!r.independent.veto?.length,templateFree:r.templateFree,dissent:r.dissent.length>0,declined:r.candidate.ok&&!r.rawAccepted,rescued:r.final.ok&&!r.rawAccepted,leak:r.final.written&&!r.final.ok&&!r.rawAccepted,held:r.inspections.before.some(x=>x.block),saved:r.control.written&&!r.control.ok&&!r.final.written,false:!r.truth.length&&r[now].length>0,disputed:Object.values(r.cross).some(x=>!x.alarm),missing:r.missing,noPeer:r.noPeer,strictPeer:r.strictPeer,noClass:r.noClass,rolled:r.checks.some(c=>c.rolledBack),partial:r.preview.length>0,unique:r.unique,generic:r.unique&&!r.fixed,common:r.common,multi:r.truth.length>1,triple:r.truth.length===3,single3:r.kind==="lost-value-open",common3:r.kind==="lost-common-open",physical:r.sweep.length>0||r.trials.some(t=>t.conditions.length),bad:r.final.written&&!r.final.ok,normal:!r.truth.length})[$('focus').value]);
 const total=selected.length,good=selected.filter(r=>!r.truth.length),bad=total-good.length;
 $('count').textContent=total+' 份 · '+bad+' 份有故障 · $'+sum(selected,r=>Number(r.bill)).toFixed(6);
 const m=$('metrics');m.replaceChildren();
 function card(title,a,b){let box=add(m,'article',title);add(box,'strong',b);add(box,'i','A 版 '+a)}
 const alerts=(r,k)=>r[k].length>0;
 function detection(k){return [
 ratio(sum(selected,r=>Number(alerts(r,k)===(r.truth.length>0))),total),
 ratio(sum(good,r=>Number(alerts(r,k))),good.length),
 ratio(sum(selected,r=>Number(r.truth.length>0&&alerts(r,k))),bad),
 ratio(sum(selected,r=>r.truth.filter(x=>r[k].includes(x)).length),sum(selected,r=>r.truth.length))]}
 const a=detection(base),b=detection(now);
 ['准确率','正常副本误报率','故障报警率',test?'故障定位率':'残留精确检出率'].forEach((label,i)=>card(label,a[i],b[i]));
 function outcome(k){const w=selected.filter(r=>r[k].written);return [ratio(w.filter(r=>!r[k].ok).length,w.length),ratio(w.filter(r=>r.truth.length&&r[k].ok).length,bad)]}
 if(test){const u=outcome('control'),v=outcome('final');card('误修 / 写出',u[0],v[0]);card('完整恢复 / 全部故障',u[1],v[1])}
 const note=$('note');note.replaceChildren();
 if(test){
  add(note,'b','同案对照 · 正确候选误拒、放行误修、完整恢复');
  const panel=add(note,'div','');panel.className='compare';
  for(const [name,field,permit] of [['A　上轮正式版','previousCandidate',r=>r.control.written],['B　只修正仲裁','previousCandidate',r=>r.patched],['C　求解与独立验收','candidate',r=>r.final.written]]){
   let box=add(panel,'article','');add(box,'b',name);
   const good=selected.filter(r=>r.truth.length&&r[field].ok), released=selected.filter(permit);
   const ok=good.filter(permit).length, wrong=released.filter(r=>!r[field].ok).length;
   add(box,'p','误拒　'+ratio(good.length-ok,good.length));
   add(box,'p','误修　'+ratio(wrong,released.length));
   add(box,'p','恢复　'+ratio(ok,bad));
  }
  const constraints=selected.flatMap(r=>Object.values(r.parameters));
  add(note,'p','反推约束覆盖 '+constraints.filter(v=>v.modes.length).length+' 个器件实例，其中 '+constraints.filter(v=>v.violation).length+' 个标称越界。B 沿用 A 的候选文件。C 重新求解并复读验收。');
 }else add(note,'p','复检模拟修复一处后的状态，分别合并各版检测与独立复审。');
 const installed=sum(selected,r=>Object.keys(r.wide).length);
 add(note,'p','全板遮值覆盖 '+installed+' 个在板电阻、电容实例，模型给出有效区间 '+sum(selected,r=>Object.values(r.wide).filter(x=>x.valid).length)+' 个。相同器件的多份副本分别计数，区间有效只表示可供复核。');
 const area=$('cases');area.replaceChildren();
 const state=r=>!r.written?'未写出':r.ok?'完整恢复':'误修';
 for(const r of selected){
  let x=add(area,'details',''),label=r.kind.split('-').map(k=>type[k]||k).join(' + ');
  let title=add(x,'summary',r.board+'　'+label+'　');add(title,'b',test?state(r.final):(r.truth.some(t=>r[now].includes(t))?'残留命中':r[now].length?'有警报':'无警报'),test&&state(r.final)==='误修'?'bad':'');
  for(const [name,key] of [['注入位置','truth'],['前版定位',base],['本版定位',now]])add(x,'p',name+'　'+(r[key].join('、')||'无'));
  if(test)add(x,'p','A 版 '+state(r.control)+'　新版 '+state(r.final)+'　独立文件核验通过 '+(r.attested?'是':'否或未触发'));
  if(test){
    if(r.candidate.written)add(x,'p','仲裁前 '+(r.rawAccepted?'放行':'拦截')+'　候选实测 '+state(r.candidate)+'　仲裁后 '+(r.final.written?'放行':'拦截'));
    add(x,'p','B 仅改仲裁　'+(!r.patched?'未放行':r.previousCandidate.ok?'完整恢复':'误修'));
    if(r.independent.veto?.length)add(x,'p','独立验收拦截　'+r.independent.veto.join('、'),'bad');
    for(const item of r.dissent){
     const e=item.evidence;
     add(x,'p',item.site+' · '+(item.cleared?'解除':'保留')+' · '+item.reason,item.cleared?'':'bad');
     add(x,'i',Object.entries(e).map(([k,v])=>k+' '+(Array.isArray(v)?v.join(' ~ '):v)).join('　'));
    }
    if(r.iterations.length)add(x,'p','联合迭代　'+r.iterations.map(g=>'第 '+g.round+' 轮 '+(g.stable?'收敛':'复算')+' '+g.selected.join(' / ')).join('　'));
    if(r.checks.length)add(x,'p','逐项核验　'+r.checks.map(c=>c.site+(c.ok?' 通过':' 回滚 ('+c.reason+')')).join('、'));
    if(r.preview.length)add(x,'p','仅留预览　'+r.preview.join('、'));
    if(r.pending.length)add(x,'p','未决　'+r.pending.join('、'));
  }
  const explain={library:'库标称不同','library agrees':'符合库标称',twin:'对称支路不一致',limit:'工况不通过','masked interval':'超出遮值区间',gross:'大幅偏离','role range':'超出角色区间',initial:'初审',independent:'独立复审','nominal agreement':'推断值相同',parallel:'并联支路'};
  for (const [ref,t] of Object.entries(r.cross))add(x,'p',ref+'　'+(t.replace?'有依据改值':t.alarm?'保留告警':t.hold?'暂缓放行':'证据不足')+'　'+(t.evidence.map(k=>explain[k]||k).join('、')||'无交叉证据'));
  for (const [key,label] of [['before','输入'],['after','试修后']]){
    const flags=r.inspections[key]; if(!flags)continue;
    add(x,'p',label+'缺件扫描　'+(flags.map(f=>(f.ref||'位号待核')+(f.alarm?' · 定位':' · 待核')+(f.slot?' · 双侧几何匹配':' · 线索未闭合')).join('、')||'未发现残留'));
  }
  if(r.joint.paths.length)add(x,'p','组合检查　'+r.joint.paths.length+' 条分支 · '+(r.joint.solved?'找到唯一可行组合':'未选定唯一组合'));
  const roleName={regulator_input:'稳压输入',regulator_output:'稳压输出',cross_rail:'跨电源轨',decoupling:'去耦',bulk:'储能',filter:'滤波',coupling:'耦合',timing:'定时',i2c_pullup:'I²C 上拉',pullup:'上拉',pulldown:'下拉',usb_rd:'USB 下拉',divider:'分压',series:'串联',led:'LED 支路',unknown:'待确认'};
  add(x,'p','器件角色　'+Object.entries(r.roles).map(([k,v])=>k+' '+(roleName[v]||v)).join('、'));
  const bounds=Object.entries(r.parameters).filter(([ref,v])=>v.modes.length);
  if(bounds.length){
   let sub=add(x,'details','');add(sub,'summary','反推可行区间 · '+bounds.length+' 件');
   for(const [ref,v] of bounds)add(sub,'p',ref+'　'+v.modes.join(' / ')+'　'+(v.satisfiable?Number(v.min.toPrecision(6))+' ~ '+(v.max===null?'∞':Number(v.max.toPrecision(6)))+(ref[0]==='C'?' pF':' Ω'):'约束冲突')+(v.violation?'　标称越界':''),v.violation?'bad':'');
  }
  if(r.inputReview.sites.length)add(x,'p','独立输入复检　'+r.inputReview.sites.join('、'));
  const masks=add(x,'details','');add(masks,'summary','逐器件遮值 · '+Object.keys(r.wide).length+' 件');
  for(const [ref,t] of Object.entries(r.wide))add(masks,'p',ref+'　'+(roleName[t.role]||t.role)+'　'+(t.valid?t.estimate+' ['+t.interval.join(' ~ ')+'] '+(ref[0]==='C'?'pF':'Ω'):'无有效估计')+(t.outside?' · 观测值超界':'')+(t.suspect?' · 待复核':''),t.suspect?'bad':'');
  function condition(ref,c){
    let values=c.results.map(v=>Object.entries(v.measured).map(([key,x])=>key+' '+x.toPrecision(4)).join(' '));
    add(x,'p',ref+' · '+c.condition.mode+' · '+c.condition.source+' · '+(!c.complete?'仿真未完成':c.constrained?'具有判据':'仅测响应'));
    if(values.length)add(x,'i','仿真测量 · '+values.join(' / '));
  }
  for(const t of r.trials){
    const unit=t.ref.startsWith('C')?' pF':' Ω',scale=t.ref.startsWith('C')?1e12:1;
    const q=v=>(v*scale).toPrecision(5)+unit;
    add(x,'p',t.ref+' · '+(roleName[t.function]||t.function)+' · '+(t.chosen?q(t.chosen):'待复核')+' · '+(t.conditions.length?'有工况证据':'无可用工况')+' · '+t.votes.map(v=>q(v.si)+' ('+(v.role||'未分类')+')').join(' / '));
    for(const c of t.conditions)condition(t.ref,c);
  }
  for(const c of r.sweep)condition(c.ref,c);
  add(x,'i',r.id+' · $'+Number(r.bill).toFixed(6));
 }
}
for(const k of ['group','focus','board'])$(k).onchange=report;
$('reset').onclick=()=>{for(const k of ['group','focus','board'])$(k).selectedIndex=0;report()};report();
</script></html>"""


def render(data):
    verify_report(data)
    rows=data["rows"]
    from verify_limits import audit
    audit(data)
    raw=json.dumps(rows,ensure_ascii=True,allow_nan=False,separators=(",",":"))
    page=PAGE
    return page.replace("__ROWS__",raw.replace("<","\\u003c"))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("ledger",type=Path)
    p.add_argument("output",type=Path)
    args=p.parse_args()
    page=render(json.loads(args.ledger.read_bytes()))
    with args.output.open("x",encoding="utf8") as f:
        f.write(page)
