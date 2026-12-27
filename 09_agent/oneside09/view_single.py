"""Render the oneside09 public report as an offline, self-contained page.

    python view_single.py report.json comparison.html

The previous viewer provides paired metrics, formatting, controls and pagination.
No inference, source project, request log or solver imports.
"""
import argparse
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path


path = Path(__file__).resolve().parents[1] / "branchwise09" / "view_branch.py"
spec = spec_from_file_location("branch_view", path)
base = module_from_spec(spec)
spec.loader.exec_module(base)
FIELDS = ("matched", "validMask", "assessed", "proof", "blocked")


def require(test, detail):
    if not test:
        raise ValueError("invalid " + detail)


def project(report):
    data = base.project(report)
    for source, out in zip(report["rows"], data["rows"], strict=True):
        # Only counts, flags, references and action labels are needed for display.
        actions = source["local"]
        require(isinstance(actions, list) and all(isinstance(s, str) and s for s in actions), "local actions")
        require(len(set(actions)) == len(actions), "duplicate local action")
        out["local"] = actions
        if "localOK" in source:
            require(type(source["localOK"]) is bool and (actions or not source["localOK"]), "local score")
            out["localOK"] = source["localOK"]
        if "inputDevices" in source:
            require(type(source["inputDevices"]) is int and source["inputDevices"] >= 0, "input devices")
            out["inputDevices"] = source["inputDevices"]
        proofs = source["proofs"]
        require(isinstance(proofs, dict), "proofs")
        out["oneSide"] = []
        for ref, entry in sorted(proofs.items()):
            require(isinstance(ref, str) and ref and isinstance(entry, dict)
                    and type(entry.get("single")) is bool, "single proof")
            if entry["single"]:
                require(entry.get("unique", True) is True, "single proof is not unique")
                out["oneSide"].append(ref)
        for key in ("scan", "finalScan"):
            if key not in source or (key == "finalScan" and "devices" not in source[key]):
                continue
            scan = source[key]
            devices = scan.get("devices")
            require(isinstance(devices, list) and len(devices) == scan["scanned"], "device count")
            seen = set()
            clean = []
            for item in devices:
                require(isinstance(item, dict) and all(type(item.get(k)) is bool for k in FIELDS),
                        "device flags")
                ref = item.get("ref")
                require(isinstance(ref, str) and ref and ref not in seen, "device reference")
                require(isinstance(item.get("result"), str) and item["result"], "device result")
                require(not item["matched"] or item["assessed"] and item["proof"], "unsupported match")
                seen.add(ref)
                clean.append({k: item[k] for k in ("ref", "result", *FIELDS)})
            out[key]["devices"] = clean
    return data


def change(template, before, after):
    if template.count(before) != 1:
        raise ValueError("unexpected viewer template near " + before[:30])
    return template.replace(before, after)


# Keep denominator definitions and predicates identical for the summary and case filters.
EXTRA = r"""
const selectors={
 singleProof:'C 有单侧料号依据',singleFault:'C 单侧料号对应同步错值',
 masked:'B 有逐件遮值记录',assessed:'B 已评估',notAssessed:'B 有未评估器件',
 validMask:'B 有有效遮值',noMask:'B 有无效或缺失遮值',proof:'B 有唯一标称依据',
 matched:'B 唯一标称吻合',blocked:'B 有逐件阻断',estimate:'B 仅估计',
 unconstrained:'B 无约束',local:'C 有局部保留',localOnly:'C 局部保留且整板未写出',
 localEquivalent:'C 局部副本已达全案等价',localHeld:'C 局部副本等价但整板未写出'
};
const hasSingleFault=r=>r.oneSide.some(k=>r.truth.includes('common:'+k));
const localOnly=r=>r.local.length>0&&!r.C.written;
function filters(r){
 const any=fn=>r.scan.devices.some(fn);
 return {
  singleProof:r.oneSide.length>0,singleFault:hasSingleFault(r),masked:r.scan.devices.length>0,
  assessed:any(x=>x.assessed),notAssessed:any(x=>!x.assessed),validMask:any(x=>x.validMask),
  noMask:any(x=>!x.validMask),proof:any(x=>x.proof),matched:any(x=>x.matched),
  blocked:any(x=>x.blocked),estimate:any(x=>x.result==='estimate only'),
  unconstrained:any(x=>x.result==='unconstrained'),local:r.local.length>0,localOnly:localOnly(r),
  localEquivalent:r.localOK===true,localHeld:r.localOK===true&&localOnly(r)
 };
}
function deviceStats(rs){
 const items=rs.flatMap(r=>r.scan.devices);
 const distinct=fn=>new Set(rs.flatMap(r=>fn(r).map(x=>JSON.stringify([r.board,x])))).size;
 const ds=new Map();
 for(const x of items)ds.set(x.result,(ds.get(x.result)||0)+1);
 return {
  total:items.length,unique:distinct(r=>r.scan.devices.map(x=>x.ref)),
  input:rs.every(r=>r.inputDevices!==undefined)?sum(rs,r=>r.inputDevices):null,
  assessed:count(items,d=>d.assessed),valid:count(items,d=>d.validMask),
  proof:count(items,d=>d.proof),matched:count(items,d=>d.matched),
  blocked:count(items,d=>d.blocked),blockedCases:count(rs,r=>filters(r).blocked),
  proofCases:count(rs,r=>r.oneSide.length>0),single:sum(rs,r=>r.oneSide.length),
  singleLocations:distinct(r=>r.oneSide),singleFaults:count(rs,hasSingleFault),
  singleBoards:new Set(rs.filter(r=>r.oneSide.length).map(r=>r.board)).size,
  local:sum(rs,r=>r.local.length),localCases:count(rs,r=>r.local.length>0),
  localOnly:count(rs,localOnly),localOps:sum(rs.filter(localOnly),r=>r.local.length),
  scored:count(rs,r=>r.local.length&&r.localOK!==undefined),equivalent:count(rs,r=>r.localOK===true),
  held:count(rs,r=>r.localOK===true&&localOnly(r)),
  results:[...ds].sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0]))
 };
}
reasonName.set('connection unresolved','连接待核实');
reasonName.set('marking unresolved','标记待核实');
reasonName.set('decoded nominal contradicts installed value','解码标称与安装值冲突');
reasonName.set('unsupported ordering or operating conflict','订货号依据不足或工况冲突');
reasonName.set('high impedance reset link','复位连接阻抗偏高');
reasonName.set('small polarized capacitor needs review','小容量有极性电容待复查');
reasonName.set('extreme masked discrepancy','遮值估计偏差过大');
reasonName.set('confirmed','已确认');
reasonName.set('estimate only','仅有估计');
reasonName.set('unconstrained','无有效约束');
reasonName.set('isolated unchanged identity','未改器件身份问题已隔离');
reasonName.set('identity intersects repair','身份问题涉及修复区域');
reasonName.set('single ordering proof','单侧订货号依据');
reasonName.set('paired free terminals','配对悬空端点');
reasonName.set('identity dispute within component group','同组器件身份有异议');
reasonName.set('combined edit mismatch','联合修改不一致');
reasonName.set('remaining exact nominal mismatch','仍有确定的标称冲突');
reasonName.set('unproven inferred value','推断值证据不足');
reasonName.set('unresolved independent review','独立盲审未通过');
reasonName.set('checked exact nominal','唯一标称已核实');
reasonName.set('unresolved independent evidence','独立依据尚有疑点');
reasonName.set('insertion and prefix inverted separately','插入和已验证步骤分别通过逆向检查');
"""

LOGIC = change(base.LOGIC, "all:true,normal:", "...filters(r),all:true,normal:")
LOGIC = change(LOGIC, "[r.id,r.board,...r.truth,",
               "[r.id,r.board,...r.oneSide,...r.local,...r.scan.devices.map(d=>d.ref),...r.truth,") + EXTRA

PANEL = r"""
<section id="evidence">
 <h2>单侧料号、遮值复查与局部保留</h2>
 <div class="compare" id="special"></div>
 <details><summary>查看 B 的逐件复查结果</summary><div id="reasonList"></div></details>
 <p class="sub">筛选保留整份副本。器件次数含同一位置在不同副本中的多次检查，独立位置按工程和位号去重。
 有效遮值、评估、唯一标称和阻断可重叠。局部副本单独保留，整板成功只按 C 的完整验收结果计算。</p>
</section>
"""

DISPLAY = r"""
function evidence(rs){
 const q=deviceStats(rs);
 const target=$('special');target.replaceChildren();
 function card(title,metric,...lines){
  const box=add(target,'article');
  add(box,'b',title);add(box,'strong',metric);
  for(const s of lines)add(box,'p',s);
 }
 card('B　未改器件复查',q.total+' 次',
  q.input===null?'仅统计未改器件':'全板遮值输入 '+q.input+' 件次',
  '独立位置 '+q.unique+' 处，已评估 '+q.assessed+' 次',
  '有效遮值 '+q.valid+' 次，唯一标称 '+q.proof+' 次，吻合 '+q.matched+' 次',
  '阻断 '+q.blocked+' 次，涉及 '+q.blockedCases+' 份副本');
 card('C　单侧料号依据',q.singleLocations+' 个独立位置',
  '涉及 '+q.singleBoards+' 个工程、'+q.proofCases+' 份副本',
  '共有 '+q.single+' 条单侧依据',
  '其中命中同步错值位号的副本 '+q.singleFaults+' 份');
 card('C　局部副本',q.local+' 项保留动作',
  '涉及 '+q.localCases+' 份副本',
  '其中整板未写出 '+q.localOnly+' 份，共 '+q.localOps+' 项动作',
  q.scored?'局部副本达全案等价 '+q.equivalent+' / '+q.scored+' 份，其中整板未写出 '+q.held+' 份':'没有局部等价判分',
  '局部保留可与整板写出同时出现。');
 const list=$('reasonList');list.replaceChildren();
 if(!q.total)add(list,'p','没有逐件复查记录。','sub');
 for(const [name,n] of q.results)add(list,'p',explain(name)+'　'+n+' 次','note');
}
function deviceDetail(box,r){
 add(box,'p','C 单侧料号依据　'+labels(r.oneSide));
 add(box,'p','C 局部保留　'+labels(r.local)+(localOnly(r)?'　·　整板未写出':''),'note');
 if(r.local.length&&r.localOK!==undefined)add(box,'p',r.localOK?'局部副本已达全案电气等价':'局部副本未达全案电气等价','sub');
 for(const [k,scan] of [['B',r.scan],['C',r.finalScan]]){
  if(!scan||!scan.devices)continue;
  const pane=add(box,'details');
  add(pane,'summary',k+' 未改器件逐项记录　'+scan.devices.length+' 次');
  for(const item of scan.devices){
   const flags=[item.validMask?'遮值有效':'遮值缺失或无效',item.assessed?'已评估':'未评估',
    item.proof?'唯一标称':'无唯一依据',item.matched?'吻合':'',item.blocked?'阻断':''].filter(Boolean);
   add(pane,'p',item.ref+'　'+explain(item.result)+'　·　'+flags.join(' / '),item.blocked?'bad':'sub');
  }
 }
}
"""

PAGE = base.PAGE.replace("BRANCHWISE 09", "ONESIDE 09").replace("未改支路扫描与器件级仲裁", "单侧料号与逐件遮值复查")
PAGE = PAGE.replace("正式基线", "统一基线").replace("残留否决", "遮值否决").replace("器件仲裁", "局部仲裁")
PAGE = change(PAGE, "复跑 8296cc5 的 intentpair09 最终组。",
              "三组共用精简前端，A 采用 00549b9 的求解与验收方法。历史成绩不直接横比。")
PAGE = change(PAGE, "沿用 A 的候选，对未改支路的电气异常追加否决。",
              "保持 A 的候选不变，按未改器件逐件遮值与单侧依据追加残留否决。")
PAGE = change(PAGE, "核对唯一标称依据，逐件审批。可以新增或重算候选、解除异议、拒绝写出。",
              "局部隔离异议，增量联合重建，逐项验收并保留可独立验证的修改。")
PAGE = change(PAGE, "all:'所有副本',normal:", "all:'所有副本',...selectors,normal:")
PAGE = change(PAGE, '<section id="safety">', PANEL + '<section id="safety">')
PAGE = change(PAGE, "function refresh(){", DISPLAY + "\nfunction refresh(){")
PAGE = change(PAGE, "table(rs);page(rs);", "evidence(rs);table(rs);page(rs);")
PAGE = change(PAGE, "const cols=add(box,", "deviceDetail(box,r);\n const cols=add(box,")
PAGE = change(PAGE, '</style>', """
#special strong{display:block;color:var(--green);font-size:21px;margin:6px 0}
#special article{border-top:3px solid var(--green)}
#special article:last-child{border-top-color:#bb7022}
#evidence details{background:#f4f8fb;border-radius:8px;padding:8px 12px}
</style>""")


def render(report):
    payload = json.dumps(project(report), ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    payload = payload.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    return PAGE.replace("__LOGIC__", LOGIC).replace("__DATA__", payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("report", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.report.resolve() == args.output.resolve():
        parser.error("choose a separate HTML path")
    args.output.write_text(render(json.loads(args.report.read_bytes())), encoding="utf8")


if __name__ == "__main__":
    main()
