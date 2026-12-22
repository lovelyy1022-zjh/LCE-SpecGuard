"""Order-free endpoint review. Application scope: direct links, pull-ups and bypass."""
import argparse
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"joint09"))
import joint
from joint import (StagedReview, Offline, Local, Replay, legacy, require, proto, read, save, make_card,
                   question, endpoint_table, rule_source, link, inspect_net, HIGH, CLEAR, PENDING)
from catalog09 import DOCS, HC, LVC, TIMER, identity, terminal, compare, verify_originals

VERSION="09.manual.1"
ROLES={"输出":"out","输入":"in","未知":"unknown"}


def role_request(net,row):
    # No list, A/B labels, supply, expected verdict, reference number or opposite endpoint.
    return question("解释单个芯片引脚功能。根据英文引脚名区分数据流向。向外发送或产生信号选输出，"
                    "接收、采样或读取信号选输入。双向或含义不明选未知。网络代号仅用于关联记录。",
                    dict(net=net,pin=row["pin"]),dict(net="s",pin="s"),
                    legacy.schema(role=list(ROLES)))


def resolve(rows,roles):
    if len(rows)!=2 or set(roles)!={r["at"] for r in rows} or sorted(roles.values())!=["in","out"]:
        return link(rows,None)
    driver,=[r for r in rows if roles[r["at"]]=="out"]
    return link(rows,driver["id"])


def semantic(engine,card,parts,ask):
    rows,gap=endpoint_table(engine.view,card)
    empty=link([],None)
    item=dict(net=card["net"],task="signal",devices=rows,final=empty,rule=empty,
              source="pending",reason=gap,roles={},citations=[])
    if gap:
        return item
    attached=[parts[r["at"].split(".")[0]] for r in rows]
    if any(p.get("name") in DOCS or "HC04" in str(p.get("name") or "").upper() for p in attached):
        for part,row in zip(attached,rows,strict=True):
            entry=terminal(part,row)
            if not entry:
                return dict(item,reason="unverified-part-pin-or-supply")
            item["citations"].append(entry)
        decision=compare(item["citations"])
        if decision is None:
            return dict(item,reason="ambiguous-manual-direction")
        return dict(item,rule=decision,final=decision,source="datasheet")
    source,gap=rule_source(rows)
    if gap:
        return dict(item,reason=gap)
    if source:
        decision=link(rows,source)
        return dict(item,rule=decision,final=decision,source="interface")
    if not ask:
        return dict(item,reason="needs-model")
    # Independent prompts. Reassociate by physical pin before comparing voltage.
    for idx,row in enumerate(rows):
        answer=ask("pin"+str(idx+1),lambda:role_request(card["net"],row))
        item["roles"][row["at"]]=ROLES[answer["role"]]
    decision=resolve(rows,item["roles"])
    if decision["driver"] is None:
        return dict(item,reason="non-complementary-roles")
    return dict(item,source="model",final=decision)


def timing_checks(parts,ask):
    checks=[]
    for ref,part in sorted(parts.items()):
        if identity(part)!=TIMER:
            continue
        pins={int(p["pinNumber"]):p["net"] for p in part["pins"]}
        if not pins[2] or pins[2]!=pins[6] or pins[4]!=pins[8] or not pins[5]:
            continue
        for num,condition in [(2,"below_half_CONT"),(6,"above_CONT")]:
            rec=dict(at=ref+"."+str(num),net=pins[num],control=pins[5],condition=condition,
                     revision=DOCS[TIMER]["revision"],page=3,prediction=None)
            if ask:
                def build():
                    return question("TLC555 的 RESET 保持高电平，TRIG 与 THRES 共用一个节点。"
                                    "手册第3页说明 TRIG 低于 CONT 的一半会置位，THRES 高于 CONT 会复位。"
                                    "根据假设的节点状态，判断 OUT 电平。仅作条件推理。",
                                    dict(at=rec["at"],net=rec["net"],condition=condition),
                                    dict(at="s",net="s",condition="s"),
                                    legacy.schema(level=["高","低","未知"]))
                rec["prediction"]=ask("timer"+str(len(checks)+1),build)["level"]
            checks.append(rec)
    return checks


def review(raw,client=None):
    engine=StagedReview(raw,Offline())
    parts={p["designator"]:p for p in json.loads(raw)["components"]}
    result=dict(version=VERSION,inputSha256=engine.run["inputSha256"],readOnly=True,executed=False,
                ready=False,items=[],requests=[],failures=[],mode="local" if client else "rules",
                filters=engine.run["filterCheck"]["paths"])
    nets=sorted(engine.view.nets)
    require(0<len(nets)<=legacy.LIMIT,"net budget")

    def ask(phase,build):
        req=proto.guard(build(),build())
        tag=f"N{idx}_{phase}"
        log=result["requests"]
        require(len(log)<legacy.LIMIT*4 and not any(r["label"]==tag for r in log),"call budget")
        r=dict(label=tag,request=req)
        log.append(r)
        r["raw"]=client.respond(req,tag)
        r["parsed"]=legacy.decode(r["raw"],req["format"])
        return r["parsed"]

    for idx,net in enumerate(nets,1):
        card=make_card(engine.view,net)
        task=legacy.classify(card)
        if task in ("bus","power") and net not in engine.paths:
            e=inspect_net(engine.view,card,task)
            decision=dict(at=e["pins"][0] if e["pins"] else None,
                          verdict=e["alert"] or e["state"],count=min(len(e["parts"]),2))
            result["items"].append(dict(net=net,task=task,source="rule",final=decision,
                                        rule=decision,electrical=e))
        elif task=="signal":
            try:
                item=semantic(engine,card,parts,ask if client else None)
            except Exception as exc:
                result["failures"].append(dict(net=net,error=type(exc).__name__))
                item=dict(task="signal",net=net,source="pending",reason="invalid-response",
                          rule=link([],None),final=link([],None),roles={},citations=[],devices=[])
            result["items"].append(item)
    try:
        result["timers"]=timing_checks(parts,ask if client else None)
    except Exception as exc:
        result["failures"].append(dict(stage="timer",error=type(exc).__name__))
        result["timers"]=timing_checks(parts,None)
    result["finalized"]=not result["failures"]
    return result


def report(run):
    title={HIGH:"超过输入上限或存在高压直连风险",CLEAR:"未发现输入过压风险",PENDING:"待查",
           "pass":"符合","missing_pullup":"缺上拉","bad_resistor":"上拉接法或阻值异常",
           "missing_decoupling":"缺合格去耦"}
    lines=["# 手册与网络审查","","只读。核对的是标称高电平上界，未验证所有负载条件下的逻辑电平兼容性。",""]
    for x in run["items"]:
        y=x["final"]
        lines += [f"## {x['net']} · {title[y['verdict']]}","",f"- 来源 {x['source']}"]
        if x["task"]=="signal":
            lines.append(f"- 驱动 {y['driver'] or '待查'}，接收 {y['receivers']}，超限候选 {y['exposed']}。")
            if x.get("reason"):
                lines.append("- "+x["reason"])
            if x["roles"]:
                lines.append(f"- 模型逐脚方向 {x['roles']}")
            for c in x["citations"]:
                lines.append(f"- {c['at']} {c['mpn']} {c['pin']} {c['role']}，供电 {c['volts']} V，"
                             f"输入上限 {c['limit'] if c['limit'] is not None else '不适用'}，"
                             f"{c['revision']} 第 {c['pages']} 页。")
        else:
            lines.append(f"- {x['electrical']['pins']}，候选 {x['electrical']['parts']}")
        lines.append("")
    for p in run["filters"]:
        for x in p["loads"]:
            lines.append(f"- 输入滤波 {p['net']} {x['at']} 回流 {x['returnNet']}，{x['state']}")
    for t in run["timers"]:
        lines.append(f"- {t['at']} {t['net']} 假设 {t['condition']}，预测 OUT {t['prediction'] or '未调用'}，"
                     f"{t['revision']} 第 3 页。")
    return "\n".join(lines)+"\n"


def write(folder,run):
    save(folder/"review.json",run)
    with (folder/"report.md").open("x",encoding="utf8",newline="\n") as f:
        f.write(report(run))


def main():
    p=argparse.ArgumentParser(description="只读手册审查，默认离线")
    p.add_argument("--input",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--originals",type=Path,help="可选，校验指定版本的三份手册原件")
    group=p.add_mutually_exclusive_group()
    group.add_argument("--local",action="store_true")
    group.add_argument("--replay",type=Path)
    a=p.parse_args()
    if a.originals:
        verify_originals(a.originals)
    raw=a.input.read_bytes()
    joint.inspect_snapshot(raw)
    a.out.mkdir(parents=True,exist_ok=False)
    client=Local(a.out) if a.local else Replay(a.replay) if a.replay else None
    run=review(raw,client)
    if a.replay:
        require(not client.invalid and not client.records,"transport mismatch")
        proto.guard(run,read(a.replay/"review.json"))
        require(report(run).encode()==(a.replay/"report.md").read_bytes(),"report mismatch")
    write(a.out,run)
    print(a.out/"report.md")
    return 0 if run["finalized"] else 1


if __name__=="__main__":
    raise SystemExit(main())
