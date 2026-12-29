"""Generate the independent board review from the redacted ledger and optional appendices."""
import argparse
import json
from pathlib import Path
import sys
from recount_trial import check

sys.path.insert(0,str(Path(__file__).resolve().parent.parent/"release09"))
from view_release import PAGE


def page():
    ui=PAGE
    edits=[
        ("data.model+' · '+data.effort","data.model+' · '+data.effort+(data.localReview?' 遮值 + Qwen3 4B 本机复审 · GPT':'')"),
        ("RELEASE 09","INDEPENDENT 09"),
        ("从器件告警到整板放行","全板独立复检与修复验收"),
        ("B 告警校正","B 追加复检"),
        ("A 复现上一版放行规则。B 沿用 A 的候选并区分告警和建议。C 加入单侧料号、跨器件共识、缺件预览与独立局部回读。",
         "A 复现上一版。B 保留同一批候选，新增独立复检否决。C 加入通道对照、缺件预览与断路仲裁。复检组的 B、C 按扫描器位点计分。"),
        ('<option value="newrelease">','<option value="intercept">拦下旧版误修</option><option value="overrule">新增误拒</option><option value="newrelease">'),
        ("local:x=>x.local.length,","local:x=>x.local.length,intercept:x=>x.A.written&&!x.A.ok&&!x.C.written,overrule:x=>x.A.ok&&x.C.correct&&!x.C.written,"),
        ("['正式告警命中位置',","[group==='main'?'正式告警命中位置':'扫描命中残留',"),
        ("['复核建议',x.remainingAdvice]", "['复核建议',x.remainingAdvice],['修前独立复检',x.residual],['修后复检待核',x.blocked],['放行判定',[x.countercheck]]"),
        ("['已生成预览',count('C','preview')]", "['初检 R/C 实例',sum(rows,x=>x.census)],['重新核对 R/C 实例',sum(rows,x=>x.inspected)],['旧版误修被拦',sum(rows,x=>x.A.written&&!x.A.ok&&!x.C.written)],['已生成预览',count('C','preview')]"),
        ("...x.B.sites,...x.C.sites","...x.B.sites,...x.C.sites,...x.residual,...x.blocked")
    ]
    for before,after in edits:
        if ui.count(before)!=1:
            raise ValueError("upstream renderer changed")
        ui=ui.replace(before,after)
    return ui


def appendix(folder):
    messages=[]
    def read(name):
        return json.loads((folder/name).read_bytes())
    if (folder/"supply/result.json").is_file():
        groups=list(read("supply/result.json")["boards"].values())
        n=sum(g["errors"] for g in groups)
        successes=sum(g["restored"] for g in groups)
        messages.append(f"真实装配与采购 BOM · {len(groups)} 个设计，{successes}/{n} 份同步错值完成双图局部恢复。")
    if (folder/"native/summary.json").is_file():
        boards=read("native/summary.json")["cases"]
        n=sum(z["sites"] for z in boards)
        hits=sum(z["exact"] for z in boards)
        successes=sum(z["complete"] for z in boards)
        cold=sum(z["independentlyColdVerified"] for z in boards)
        strict=sum(z["strictTrace"] for z in boards)
        messages.append(f"嘉立创 EDA · 三故障定位 {hits}/{n} 处，首次验收 {successes}/{len(boards)}，逐次快照一致 {strict}/{len(boards)}，事后冷读等价 {cold}/{len(boards)}。")
    if (folder/"native/bom_summary.json").is_file():
        v=read("native/bom_summary.json")
        messages.append(f'原生 BOM · 定位 {v["exact"]}/{v["sites"]} 处同步错值，首次验收'+("通过。" if v["complete"] else "拒收。")+f'另行冷读确认恢复 {v["restored"]}/{v["sites"]} 处。')
    return messages


def build(source,output):
    data=json.loads(source.read_bytes())
    check(data)
    data["appendix"]=appendix(source.parent)
    if "localReview" in data:
        r=data["localReview"]
        valid=sum(q["valid"] for q in r["receipts"].values())
        data["appendix"].insert(0,f'复审变更 · GPT 复审未取得有效回执。三组共用同一批本机盲审，{r["logical"]} 项复核去重为 {r["unique"]} 次 Qwen3 4B 推理。{valid} 份回复通过格式校验，其他回复按拒收处理。')
    body=json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(",",":")).replace("<","\\u003c")
    with output.open("x",encoding="utf8",newline="\n") as f:
        f.write(page().replace("__PAYLOAD__",body))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",type=Path)
    cli.add_argument("output",type=Path)
    args=cli.parse_args()
    build(args.source,args.output)
