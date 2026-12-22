"""Check public indicators against local transport replies. Keep drill-down data private."""
import json
from pathlib import Path
import sys
from decimal import Decimal

from metrics_joint import check, read, sha, validate, FAULTS

HIGH="high_to_low"
CLEAR="no_high_to_low"


def wire(folder):
    records={}
    for p in sorted(folder.glob("[0-9][0-9][0-9]_*.json")):
        w=read(p)
        if not w["request"]:
            continue
        tag=w["label"]
        check(tag not in records and w["status"]==200,"call status")
        data=json.loads(w["request"]["messages"][1]["content"])
        reply=json.loads(json.loads(w["raw"])["message"]["content"])
        records[tag]=(data,reply)
    return records


def check_old(x,tag,calls,run,indicator):
    if x["task"]=="signal":
        data,ans=calls.get(tag+"_reanswer",calls[tag])
        check(data["net"]==x["net"],"old binding")
        verdict={"CROSS_DOMAIN":HIGH,"SAME_DOMAIN":CLEAR}.get(ans["verdict"],"pending")
        anchor=ans["at"] in [x["driver"]]+(x["exposed"] or x["receivers"])
        correct=anchor and verdict==x["verdict"]
    else:
        data,position=calls[tag+"_anchor"]
        check(data["net"]==x["net"],"wrong target")
        count=calls[tag+"_count"][1]["count"]
        decision=calls[tag+"_decide"][1]["result"]
        verdict={"异常":"bad_resistor","正常":"pass","未知":"pending",
                 "缺失":"missing_pullup" if x["task"]=="bus" else "missing_decoupling"}[decision]
        ans=dict(at=position["at"],count=count,verdict=verdict)
        correct=(ans["at"] in x["allowed"] and verdict==x["verdict"] and
                 (x["task"]=="power" or count==["0","1","2+"][x["count"]]))
    alert=any(f["confirmed"] and f["net"]==x["net"] and f["evidence"]==ans["at"] for f in run["findings"])
    check(dict(correct=correct,alert=alert,hit=correct and alert and x["verdict"] in FAULTS)==indicator,
          "old disagreement")
    return ans


def check_signal(x,tag,calls,item,indicator):
    data,ans=calls[tag+"_semantic"]
    rows={r["id"]:r for r in data["devices"]}
    check(data["net"]==x["net"] and list(rows.values())==item["devices"],"binding")
    driver=rows.get(ans["source"],{}).get("at")
    verdict={"风险":HIGH,"无":CLEAR,"未知":"pending"}[ans["risk"]]
    check(item["model"]==dict(driver=driver,verdict=verdict),"model attribution")
    if tag+"_direction" in calls:
        again,second=calls[tag+"_direction"]
        check(again["net"]==x["net"] and again["devices"]==[
            {k:v for k,v in r.items() if k!="volts"} for r in rows.values()],"recheck drift")
        check(item["recheck"]==second["source"],"different recheck")
        if item["source"]=="model-direction":
            check(driver and second["source"]==ans["source"] and item["final"]["driver"]==driver,
                  "unsupported direction")
    for track in ("rule","final"):
        decision=item[track]
        if decision["driver"]:
            volts={r["at"]:Decimal(str(r["volts"])) for r in rows.values()}
            v=volts.pop(decision["driver"])
            low=sorted(k for k,n in volts.items() if v-n>Decimal("0.05"))
            check(low==sorted(decision["exposed"]) and sorted(volts)==sorted(decision["receivers"]),
                  "mixed endpoints")
            check(decision["verdict"]==(HIGH if low else CLEAR),"wrong voltage comparison")
    check(indicator["modelDriver"]==(driver==x["driver"]),"driver metric")


def audit(store):
    result=read(store/"paired.json")
    check(sha(store/"seal.json")==result["seal"],"seal")
    seal=read(store/"seal.json")
    dest=store/"measured"
    check(result["freeze"]==seal["freeze"] and
          {f.relative_to(dest).as_posix():sha(f) for f in dest.rglob("*") if f.is_file()}==seal["files"],
          "manifest")
    keys=validate(result)
    lines=["# 跨器件协同审查逐项对照","","旧版列为最终回答。模型列为新版协同流程的首次模型判断，电气规则项不调用模型。",
           "信号网要求发送端、全部接收端、低压接收端和风险判断匹配。风险筛查以项目标称电压为依据。",""]
    n=0
    for name,labels in keys.items():
        base=dest/name
        nets=sorted(n["net"] for n in read(Path(__file__).parent/"boards"/(name+".json"))["nets"])
        old,new=wire(base/"old"),wire(base/"joint")
        baseline=read(base/"old/review.json")
        joint=read(base/"joint/review.json")
        lines+=[f"## {name} · [旧版](private/measured/{name}/old/report.md) · "
                f"[协同审查](private/measured/{name}/joint/report.md)","",
                "|网络|预期|旧版|模型首答|纯规则|协同|依据|协同正确|","|---|---|---|---|---|---|---|---|"]
        for i,x in enumerate(labels):
            row=result["boards"][name]["items"][i]
            item,=[r for r in joint["items"] if r["net"]==x["net"]]
            tag="N"+str(nets.index(x["net"])+1)
            first=check_old(x,tag,old,baseline,row["old"])
            if x["task"]=="signal":
                check_signal(x,tag,new,item,row)
            for track in ("model","rule","final"):
                answer=item[track]
                if answer is None:
                    check(track=="model" and x["task"]!="signal","missing answer")
                    continue
                a=row["joint" if track=="final" else track]
                ok=answer["verdict"]==x["verdict"]
                if x["task"]=="signal":
                    ok=ok and answer["driver"]==x["driver"]
                else:
                    ok=ok and answer["at"] in x["allowed"] and (x["task"]!="bus" or answer["count"]==x["count"])
                check(ok==a["correct"] and a["alert"]==(answer["verdict"] in FAULTS),"indicator mismatch")
            def show(a):
                if not a:
                    return "—"
                return str(a.get("driver") or a.get("at") or "—")+" "+a["verdict"]
            outcome="是" if row["joint"]["correct"] else "否"
            lines.append(f"|{x['net']}|{show(x)}|{show(first)}|{show(item['model'])}|{show(item['rule'])}|"
                         f"{show(item['final'])}|{item['source']}|{outcome}|")
            n+=1
        lines.append("")
    print("checked",n,"paired decisions")
    return "\n".join(lines)+"\n"


if __name__=="__main__":
    store=Path(sys.argv[1])
    detail=audit(store)
    if "--detail" in sys.argv[2:]:
        with (store.parent/"逐项对照.md").open("x",encoding="utf8",newline="\n") as f:
            f.write(detail)
