"""Create a local, stand-alone Chinese dashboard from the public proof09 case ledger."""
import argparse
import json
import sys
from pathlib import Path

STUDY = Path(__file__).resolve().parents[1]/"09_agent"/"proof09"
sys.path.insert(0, str(STUDY))
from proof_recount import verify, group_stats

PAGE = r"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>PCB · 制造证据仲裁与缺件重建</title>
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
#goals{display:grid;grid-template-columns:repeat(auto-fit,minmax(155px,1fr));gap:9px}#goals div{padding:12px 14px;border-radius:10px;background:white;border:1px solid #d3e2df}#goals b{font-size:22px;display:block}#goals span{font-size:13px}
</style><main><header><small>LCE-SpecGuard　/　09　·　12 个主测工程 ＋ 2 个附加工程</small><h1>制造证据仲裁与缺件重建</h1>
<p>A 为上轮方案，B 增加缺件核验和制造证据仲裁，C 再加入几何约束求解。</p><p id="fees"></p></header>
<div id="error" role="alert"></div><h2>正式盲测 · C 组主测目标</h2><section id="goals"></section>
<p id="warning" class="warn">23 份错误通过件中，19 份原理图方向有差异，4 份缺少采购属性。保留实验原分数。</p>
<details id="later"><summary><b>解封后 · 安全拦截回放</b><span class="tag" id="replay"></span></summary><article id="replay-text"></article></details>
<h2>冻结方案同组对照</h2>
<nav><select id="group" aria-label="样本"><option value="main">主测</option><option value="residual">独立复检</option><option value="peer">附加 · 无相同支路</option><option value="strict">附加 · 严格无模板</option></select>
<select id="board" aria-label="工程"><option value="">全部工程</option></select>
<select id="focus" aria-label="分组"><option value="">全部副本</option>
<option value="flip">新增局部同步修复</option><option value="partial">局部修对，整板未通过</option><option value="normal">正常板</option><option value="common">含同步错值</option><option value="strict">严格无模板</option>
<option value="triple">三故障</option><option value="evidence">使用制造证据仲裁</option><option value="remaining">仍有位号差异</option><option value="shape">新增缺件重建</option><option value="caught">独立扫描新增缺件定位</option><option value="multi">多页设计</option><option value="literal">特殊标称复核</option><option value="sim">隐藏属性已恢复</option><option value="cal">贴片校准通过</option><option value="power">隐式电源接点</option><option value="improved">几何求解后挽回</option><option value="iteration">至少三步</option><option value="all">全部位点修对</option><option value="local">局部修改</option>
<option value="fp">误报</option><option value="wrong">错误放行</option><option value="reject">误拒</option>
<option value="newrelease">新增放行</option><option value="intercept">C 拦截 A 误修</option><option value="overrule">新增误拒</option></select>
<input type="search" id="search" placeholder="位号或故障类型" aria-label="搜索"><button id="reset">重置</button></nav>
<div class="box"><table><thead><tr><th>当前筛选</th><th>A 上轮方案</th><th>B 制造证据</th><th>C 联合求解</th></tr></thead><tbody id="body"></tbody></table></div>
<p id="extra">定位需要匹配故障类型、位号和相应焊盘。误拒分母为正确送验副本，误修分母为全部放行副本。横线表示分母为零。<br>同步错值恢复按局部位点计。缺件恢复核对标称、几何和网络。同步随整板通过要求该位点修对且整板验收成功。放行只写入试验副本。</p>
<h2>主测三故障 · 全部 48 份</h2>
<div class="box"><table><thead><tr><th>方案</th><th>全部定位</th><th>三处修对</th><th>整板等价</th><th>正确放行</th></tr></thead><tbody id="joint"></tbody></table></div>
<p id="scope"></p>
<h2 id="count"></h2><div id="list"></div></main>
<script>
const data=__DATA__, rows=data.rows, id=k=>document.getElementById(k),arms=['A','B','C'];
const esc=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const arr=s=>esc(s.join(' · ')||'无'), v=k=>id(k).value;
const filters={evidence:r=>r.C.arbitrated,remaining:r=>r.C.residual,shape:r=>r.C.rebuilt&&!r.B.rebuilt,caught:r=>r.C.sites.some(t=>t.startsWith('lost:')&&!r.A.sites.includes(t)),flip:r=>r.B.commonPreview>r.A.commonPreview,partial:r=>r.C.hits.length&&!r.C.ok,normal:r=>!r.truth.length,common:r=>r.commonFault,strict:r=>r.templateFree,triple:r=>r.truth.length===3,
multi:r=>r.sheets>1,literal:r=>r.C.literal>0,sim:r=>r.C.simulation==="semantic",cal:r=>r.C.calibration==="strong",power:r=>r.C.powerPins>0,improved:r=>!r.B.written&&r.C.ok,iteration:r=>r.C.steps>=3,all:r=>r.truth.length&&r.C.hits.length===r.truth.length,local:r=>r.C.edits.length,fp:r=>!r.truth.length&&r.C.sites.length,wrong:r=>r.C.written&&!r.C.ok,
reject:r=>r.C.correct&&!r.C.written,newrelease:r=>r.C.written&&!r.A.written,
intercept:r=>r.A.written&&!r.A.ok&&!r.C.written,overrule:r=>r.A.ok&&r.C.correct&&!r.C.written};
function label(a){return a.ok?'整板成功':a.written?'错误放行':a.correct?'误拒':a.offered?'拦截错误候选':a.preview?'仅预览':'未送验'}
function expand(r){
const reason={'unresolved population':'装配差异未解','population disagreement':'装配位号不一致','unselected XML or invalid mapping':'越权变更或端子映射有误','paired land constraints':'焊盘几何与走线联合定位','power dispute on reconstruction':'缺件同时涉及隐式接点','changed power binding':'恢复前后电源绑定改变','new implicit witness':'证据依赖本次修复','unresolved findings':'存在残留报警','no independent value':'缺少独立标称依据','unverified hidden text pose':'隐藏属性位置待确认','uncalibrated placement':'坐标未校准','unverified simulation option':'仿真属性待复核','uncertified geometry':'几何证据不足','rollback':'修复回滚','unsupported target':'编辑对象未核实','strong':'已校准','weak':'证据不足','ignored':'未使用','absent pose':'无记录','inconsistent':'冲突','legacy':'旧版本','semantic':'已恢复属性值','unconfirmed':'未核准','none':'无新增','not rebuilt':'未重建','open':'断路','common':'同步错值','value':'单侧错值','lost':'双端缺件','matched':'已核准','conflict':'证据冲突','pin disagreement':'接点冲突','unknown':'无标称依据','dnp':'不装配','absent':'清单无有效装配','other':'其他器件','unreadable':'标称无法解析','mismatch':'标称不符','split':'双图异值','missing':'仍缺件','outstanding alarms':'仍有报警','failed transaction':'阶段核验未通过','weak geometry':'几何证据不足','unresolved BOM population':'清单存在未匹配器件','single':'单域缺失','no joint geometry':'缺少双图几何证据','ambiguous binding':'多解','unsupported or conflicting assembly row':'装配证据不足或冲突','unsupported sheet count':'多页未自动重建','assembly and joint geometry':'装配和几何吻合'};
const tr=x=>reason[x]||x;
return '<p>盲号　'+esc(r.id)+'　·　'+r.sheets+' 页　·　'+(r.templateFree?'严格无模板':'常规分组')+'</p>'+arms.map(k=>{const a=r[k],c=a.coverage;
return '<p><b>'+k+'　'+label(a)+'</b><br>定位　'+arr(a.sites)+'<br>已改　'+arr(a.edits)+'　　修对　'+arr(a.hits)+'<br>拦截原因　'+arr(a.reasons.map(tr))+(a.geometryReason?'<br>缺件　'+esc(tr(a.geometryReason))+(a.usedPlacement?'，使用已校准坐标':''):'')+(k==='A'?'':'<br>迭代　'+a.steps+' 个步骤，'+a.failed+' 次回滚，电源接点 '+a.powerPins+' 个<br>贴片坐标　'+esc(tr(a.calibration==='absent'?'absent pose':a.calibration))+'　隐藏字段　'+esc(tr(a.simulation))+'　特殊标称　'+a.literal+' 处<br>制造证据仲裁　'+a.arbitrated+' 件　　装配差异　'+a.population+' → '+a.residual+'　　待定姿态　'+a.hypotheses+' 项　　逆向变更复核　'+(a.conserved?'通过':'拦截'))+'<br>复扫　'+c.pins+' 个接点，'+c.passives+' 个电阻电容位号，BOM 定值 '+c.numeric+' 个<br>'+arr(Object.entries(c.states).map(([s,n])=>tr(s)+' '+n))+'</p>'}).join('')}
function refresh(){
 let g=v('group'),q=v('search').trim().toLowerCase(), sample=rows.filter(r=>r.group===g&&(!v('board')||r.board===v('board'))&&
 (!v('focus')||filters[v('focus')](r))&&[r.id,r.kind,...r.truth,...r.C.sites].join(' ').toLowerCase().includes(q));
 const n=sample.length,bad=sample.filter(r=>r.truth.length),m=bad.length;
 const tbl=arms.map(k=>{
 const s=f=>sample.reduce((a,r)=>a+Number(f(r[k],r)),0),hits=(a,r)=>r.truth.filter(t=>a.sites.includes(t)).length;
 const fp=s((a,r)=>!r.truth.length&&!!a.sites.length),found=s((a,r)=>!!r.truth.length&&!!a.sites.length),write=s(a=>a.written),ok=s(a=>a.ok);
 return [[found+n-m-fp,n],[fp,n-m],[found,m],[s(hits),s((a,r)=>r.truth.length)],[s(hits),s(a=>a.sites.length)],
 [s(a=>a.correct&&!a.written),s(a=>a.correct)],[write-ok,write],[ok,m],[s(a=>a.commonPreview),s((a,r)=>r.commonFault)],[s(a=>a.rebuilt),s((a,r)=>r.truth.some(t=>t.startsWith("lost:")))],[s(a=>a.hits.length),s(a=>a.edits.length)],[s(a=>a.ok?a.commonPreview:0),s((a,r)=>r.commonFault)]]});
 id('body').innerHTML=['板级准确率','正常误报率','缺陷检出率',g==='residual'?'残留检出率':'故障定位率','报点精确率','误拒率','误修率','整板修复率','同步错值恢复','缺件恢复','局部修改正确率','同步随整板通过'].map((t,i)=>'<tr><td>'+t+'</td>'+tbl.map(col=>{let [a,b]=col[i];return '<td>'+(b?(100*a/b).toFixed(2)+'%':'—')+'<span>'+a+' / '+b+'</span></td>'}).join('')+'</tr>').join('');
 id('count').textContent='逐案复查 · '+n+' 份副本';
 id('list').innerHTML=sample.map((r,i)=>'<details data-i="'+i+'"><summary><b>'+esc(r.board)+'　'+esc(r.kind)+'</b><span>'+arr(r.truth)+'</span><span class="'+(r.C.written&&!r.C.ok||r.C.correct&&!r.C.ok?'warn':'tag')+'">'+label(r.C)+'</span></summary><article></article></details>').join('')||'没有匹配的副本';
 id('list').querySelectorAll('details').forEach(x=>x.ontoggle=()=>{if(x.open)x.querySelector('article').innerHTML=expand(sample[x.dataset.i])})
}
try{
 const m=data.metrics, a=data.replay;
 id('replay').textContent='整板 '+a.good+'/'+m.faults+'　误放 '+a.error+'/'+a.written;
 id('replay-text').textContent='对冻结候选重新验收，拦住 '+a.stop+' 份，增补通过 '+a.add+' 份，误拒 '+a.reject+'/'+m.correct+'。此处使用已看过的案例。两块严格无模板附加板共 6 份，新候选中有 '+a.manual+' 份整板预览等价，全数需要人工确认。';
 id("joint").innerHTML=arms.map((k,i)=>{let o=data.joint[k];return '<tr><td>'+k+'</td>'+[o.completeLocation,o.allTargets,o.correct,o.repaired].map(t=>'<td>'+t+'</td>').join('')+'</tr>'}).join('');
 const u=data.strict;
 id("scope").textContent='另测两块严格无模板板，每板一个位点，共 '+u.cases+' 份，局部重建命中 '+u.rebuilt+' 份，另有 '+u.withHypotheses+' 份保留姿态候选，其中 '+u.poseMatches+' 份含参考姿态，整板通过 '+u.repaired+' 份。主测有 '+m.withArbitration+' 份使用制造证据仲裁，复扫后仍有 '+m.stillMissing+' 份存在装配数量或位号差异。';
 const goals=[['误修率',m.misrepair,m.written,'= 0%',m.misrepair===0],['误拒率',m.falseReject,m.correct,'< 30%',m.falseReject*10<3*m.correct],['同步局部恢复',m.restored,m.common,'> 85%',m.restored*100>85*m.common],['整板成功率',m.repaired,m.faults,'> 30%',m.repaired*10>m.faults*3]];
 id('goals').innerHTML=goals.map(([n,v,t,target,pass])=>'<div>'+esc(n)+'<b>'+(t?(100*v/t).toFixed(2)+'%':'—')+'</b><span class="'+(t&&pass?'tag':'warn')+'">'+(t?(pass?'达标':'未达标'):'无样本')+' · 目标 '+esc(target)+'</span></div>').join('');
 id('fees').textContent='主组 12 份装配清单 · '+data.placements+' 份贴片坐标表 · 240 份主测 · 48 份复检 · 主测仅使用本地规则与装配证据';
 function regroup(){
   const projects=id('board');projects.length=1;
   [...new Set(rows.filter(r=>r.group===v('group')).map(r=>r.board))].sort().forEach(b=>projects.add(new Option(b,b)));
   id('focus').selectedIndex=0;id('search').value='';refresh()
 }
 id('group').onchange=regroup;
 ['board','focus'].forEach(k=>id(k).onchange=refresh);id('search').oninput=refresh;
 id('reset').onclick=()=>{id('group').selectedIndex=0;regroup()};regroup()
}catch(e){id('error').textContent=e.message}
</script></html>"""


def render(path):
    verify(STUDY/"report.json")
    data = json.loads((STUDY/"report.json").read_bytes())
    tables = sum(len(v["placements"]) for v in data["contracts"].values())
    for k, n in (("peer",14), ("strict",6)):
        addon = json.loads((STUDY/(k+".json")).read_bytes())
        rows = addon["rows"]
        if (len(rows) != n or any(group_stats(rows, arm) != addon["metrics"]["all"][arm] for arm in "ABC")
                or not all(row["templateFree"] if k == "strict" else row["noPeer"] for row in rows)):
            raise ValueError("invalid supplement")
        data["rows"].extend(dict(r, group=k) for r in rows)
    if len({r["id"] for r in data["rows"]}) != 308:
        raise ValueError("overlapping inputs")
    extra = STUDY.parent/"proof_extra09"
    replay = json.loads((extra/"replay.json").read_bytes())
    ranked = json.loads((extra/"rebuild/results.json").read_bytes())["groups"]["extension"]["rows"]
    primary = {r["id"]:r for r in data["rows"] if r["group"] == "main"}
    trials = [v for v in replay["rows"] if v["group"] == "main"]
    if (replay["parent"] != data["lock"] or len(trials) != len(primary)
            or {t["id"] for t in trials} != primary.keys()
            or any(t["correct"] != primary[t["id"]]["C"]["correct"] for t in trials)
            or {r["id"] for r in ranked} != {r["id"] for r in data["rows"] if r["group"] == "strict"}):
        raise ValueError("mismatched post-unseal decisions")
    counters = dict(good=sum(t["allow"] and t["correct"] for t in trials),
                    error=sum(t["allow"] and not t["correct"] for t in trials),
                    written=sum(t["allow"] for t in trials),
                    stop=sum(t["prior"] and not t["allow"] for t in trials),
                    add=sum(not t["prior"] and t["allow"] for t in trials),
                    reject=sum(not t["allow"] and t["correct"] for t in trials),
                    manual=sum(r["wholePreview"] for r in ranked))
    body = json.dumps({"replay": counters,"rows": data["rows"], "placements": tables, "metrics": data["summary"]["main"]["C"], "joint": data["summary"]["triple"], "strict": addon["metrics"]["strict"]["C"]}, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    with path.open("x", encoding="utf-8") as f:
        f.write(PAGE.replace("__DATA__", body))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    render(parser.parse_args().output)
