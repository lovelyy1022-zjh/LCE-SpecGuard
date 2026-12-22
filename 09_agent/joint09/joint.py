"""Read-only component-to-component review with a separate raw model track."""
import argparse
from decimal import Decimal
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"steps09"))
from staged import (StagedReview, legacy, proto, make_card, require, Local, Replay, read,
                    inspect_snapshot)
from screen_steps import inspect_net
from focused import question
from review_focus import Offline
from agent import save

TRIAL_VERSION = "09.joint.1"
VERSION = "09.joint.2"
HIGH = "high_to_low"
CLEAR = "no_high_to_low"
PENDING = "pending"
ROLES = {"controller","peripheral"}
SPI = {"MOSI":"controller","SCK":"controller","MISO":"peripheral"}
CHOICE = {"风险":HIGH, "无":CLEAR, "未知":PENDING}


def endpoint_table(view, card):
    """No component metadata except a validated, explicit SPI role enters model requests."""
    dom = card["domainEvidence"]
    if (not dom["applicable"] or dom["icsWithoutDomain"] or
        set(card["pins"]) != set(card["icPins"]) or not 2 <= len(card["icPins"]) <= 6):
        return [], "incomplete-or-nondirect"
    volts = {x["at"]:x["volts"] for group in dom["voltsByIC"].values() for x in group}
    rows = []
    used = set()
    for i, at in enumerate(sorted(card["icPins"])):
        ref = at.split(".")[0]
        pin = str(card["pins"][at] or "").upper()
        if (ref in used or at not in volts or len(dom["byIC"].get(ref,[])) != 1 or
                not pin or pin.startswith(("GPIO","BIDIR","IO","SDA","SCL","OD_","DIO","OPEN_DRAIN","TRI_"))):
            return [], "incomplete-or-bidirectional"
        used.add(ref)
        role = "device"
        if pin in SPI:
            role = (view.components[ref].get("otherProperty") or {}).get("spiRole")
            if role not in ROLES:
                return [], "missing-spi-role"
        rows.append(dict(id=chr(65+i),at=proto.symbol(at),pin=proto.symbol(pin),
                         role=role,volts=volts[at]))
    if any(r["pin"] in SPI for r in rows):
        if (len({r["pin"] for r in rows}) != 1 or
                sum(r["role"]=="controller" for r in rows)!=1 or
                (rows[0]["pin"]=="MISO" and len(rows)!=2)):
            return [], "ambiguous-spi"
    return rows, None


def rule_source(rows):
    if rows[0]["pin"] in SPI:
        return next(r["id"] for r in rows if r["role"] == SPI[r["pin"]]), None
    # Only explicit unidirectional pin families. Generic prefixes such as PA and GPIO are unsafe.
    drivers = {"TX","TXD","OUT","DOUT","SDO","Q","PWM","DRV"}
    sinks = {"RX","RXD","IN","DIN","SDI","EN","RESET","TRIG"}
    definite = [r["id"] for r in rows if r["pin"] in drivers]
    if len(definite)>1 or all(r["pin"] in sinks for r in rows):
        return None,"non-unique-source"
    if len(definite)==1 and all(r["id"] in definite or r["pin"] in sinks for r in rows):
        return definite[0],None
    if definite or any(r["pin"] in sinks for r in rows):
        return None,"partial-direction"
    if len(rows)!=2 or rows[0]["pin"]==rows[1]["pin"]:
        return None,"unsupported-direction"
    return None,None


def link(rows, source):
    if not source or source=="?":
        return dict(driver=None, receivers=[], exposed=[], verdict=PENDING)
    driver, = [r for r in rows if r["id"]==source]
    loads = [r for r in rows if r["id"] != source]
    # Compare nominal decimal voltages exactly at the inclusive 50 mV boundary.
    threshold = Decimal(str(driver["volts"])) - Decimal("0.05")
    exposed = [x["at"] for x in loads if Decimal(str(x["volts"])) < threshold]
    return dict(driver=driver["at"], receivers=[x["at"] for x in loads], exposed=exposed,
                verdict=HIGH if exposed else CLEAR)


def prompt(net, rows, direction_only):
    data, shape = [], dict(id="s",at="s",pin="s",role="s")
    if not direction_only:
        shape["volts"] = "n"
    for r in rows:
        data.append({k:r[k] for k in shape})
    enums = dict(source=[r["id"] for r in rows]+["?"])
    system = ("这是不同芯片之间的单向直连信号，只有一个发送端。依据引脚功能和器件角色，"
              "选择驱动信号的发送端 id，其他端均接收。SPI 的 MOSI 和 SCK 由 controller 发送，"
              "MISO 由 peripheral 发送。不能确定方向选 ?。")
    if direction_only:
        system += "只判断哪个器件向外发送，勿根据端点的排列顺序推断。"
    else:
        enums["risk"] = list(CHOICE)
        system += ("volts 是芯片的供电电压。若发送端比任一接收端高出超过 0.05 V，选风险。"
                   "发送端电压相等或较低选无。证据不足选未知。")
    return question(system, dict(net=net,devices=data), dict(net="s",devices=[shape]),
                    legacy.schema(**enums))


def signal(view, card, ask, guard_order=True):
    net = card["net"]
    rows, gap = endpoint_table(view,card)
    fixed = None
    if not gap:
        fixed,gap = rule_source(rows)
    rule = link(rows,fixed)
    item = dict(net=net,task="signal",devices=rows,rule=rule,model=None,
                final=rule,source="rule" if fixed else "pending",reason=gap,conflicts=[])
    if gap or ask is None:
        return item
    first = ask("semantic",lambda:prompt(net,rows,False))
    proposed = link(rows,first["source"])
    item["model"] = dict(driver=proposed["driver"],verdict=CHOICE[first["risk"]])
    issues = item["conflicts"]
    if not fixed:
        issues.append("unresolved-direction")
    elif first["source"] != fixed:
        issues.append("direction-disagreement")
    if proposed["verdict"] != CHOICE[first["risk"]] or first["source"]=="?":
        issues.append("voltage-or-evidence")
    answer = first["source"]
    if issues:
        # Relabel positions on reversal. Compare physical endpoints, never two identical letters.
        second = rows
        if guard_order and not fixed:
            second = [dict(r,id=rows[i]["id"]) for i,r in enumerate(reversed(rows))]
        choice = ask("direction",lambda:prompt(net,second,True))["source"]
        if second is not rows:
            by_pin = {r["at"]:r["id"] for r in rows}
            translated = {r["id"]:by_pin[r["at"]] for r in second}
            answer = translated.get(choice,"?")
            item["reversedChoice"] = choice
        else:
            answer = choice
        item["recheck"] = answer
    if fixed:
        # A model cannot negate a well-defined interface or its numeric comparison.
        item["source"] = "agreement" if answer==fixed else "rule"
        if answer!=fixed:
            item["reason"] = "model-disagrees-with-explicit-direction"
    elif answer != "?" and answer==first["source"]:
        item["source"] = "model-direction"
        item["final"] = link(rows,answer)
    else:
        item["reason"] = "unresolved-direction"
    return item


def review(raw, client=None, *, guard_order=True):
    engine = StagedReview(raw, Offline())
    run = dict(version=VERSION if guard_order else TRIAL_VERSION,
               inputSha256=engine.run["inputSha256"],readOnly=True,executed=False,
               ready=False,items=[],requests=[],failures=[],mode="local" if client else "rules")
    nets = sorted(engine.view.nets)
    require(0<len(nets)<=legacy.LIMIT,"net budget")
    for i,net in enumerate(nets,1):
        card = make_card(engine.view,net)
        task = legacy.classify(card)
        if task in ("bus","power") and net not in engine.paths:
            evidence = inspect_net(engine.view,card,task)
            decision = dict(at=evidence["pins"][0] if evidence["pins"] else None,
                verdict=evidence["alert"] or evidence["state"],count=min(len(evidence["parts"]),2))
            run["items"].append(dict(task=task,net=net,electrical=evidence,source="rule",
                                     rule=decision,model=None,final=decision))
        if task!="signal":
            continue

        def ask(phase, build):
            req = proto.guard(build(),build())
            label = f"N{i}_{phase}"
            require(not any(x["label"]==label for x in run["requests"]), "duplicate")
            rec = dict(label=label,request=req)
            run["requests"].append(rec)
            rec["raw"] = client.respond(req,label)
            rec["parsed"] = legacy.decode(rec["raw"],req["format"])
            return rec["parsed"]

        try:
            item = signal(engine.view,card,ask if client else None,guard_order)
        except Exception as exc:
            run["failures"].append(dict(net=net,error=type(exc).__name__))
            item = signal(engine.view,card,None)
            item["reason"] = "model-failed"
        run["items"].append(item)
    run["finalized"] = not run["failures"]
    return run


def report(run):
    lines = ["# 跨器件协同审查", "", "只读项目筛查。高压直连按供电域估算，需核对实际 IO 电压和输入容限。"
             "仅覆盖单向直连信号、上拉及板载电源去耦。", "",
             "来源 "+run["mode"]+"，模型异常 "+str(len(run["failures"]))+" 项。", ""]
    titles = {HIGH:"高压直连风险",CLEAR:"未发现高压直连",PENDING:"待查",
              "pass":"符合", "missing_pullup":"缺上拉", "bad_resistor":"上拉连接或阻值异常",
              "missing_decoupling":"缺合格去耦"}
    for x in run["items"]:
        y = x["final"]
        lines += [f"## {x['net']} · {titles[y['verdict']]}", ""]
        if x["task"] == "signal":
            lines.extend(f"- {r['id']} {r['at']} {r['pin']} {r['role']}，{r['volts']:g} V" for r in x["devices"])
            lines += [f"- 发送端 {y['driver'] or '待查'}，接收端 {', '.join(y['receivers']) or '待查'}，"
                      f"低压接收端 {', '.join(y['exposed']) or '无已确认对象'}。",
                      f"- 依据 {x['source']}，模型首答 {x['model']}，复核 {x.get('recheck','无')}，"
                      f"分歧 {x['conflicts']}，备注 {x['reason'] or '无'}。"]
            if "reversedChoice" in x:
                lines.append(f"- 换序后原答 {x['reversedChoice']}，已按物理引脚映射回原编号比较。")
        else:
            e = x["electrical"]
            lines += [f"- 芯片脚 {', '.join(e['pins'])}，目标 {e.get('destination','待查')}，"
                      f"范围 {e.get('limits',[])} {e.get('unit','')}，{e.get('reason','规则检查')}。"]
            lines.extend(f"- {p['ref']} {p['value']:g} {e['unit']} → {p['other'][0]}" for p in e["parts"])
        lines.append("")
    return "\n".join(lines)+"\n"


def write(dest,run):
    save(dest/"review.json",run)
    with (dest/"report.md").open("x",encoding="utf8",newline="\n") as fp:
        fp.write(report(run))


def main():
    p=argparse.ArgumentParser(description="只读跨器件协同检查，默认离线")
    p.add_argument("--input",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    choice=p.add_mutually_exclusive_group()
    choice.add_argument("--local",action="store_true")
    choice.add_argument("--replay",type=Path)
    a=p.parse_args()
    raw=a.input.read_bytes()
    inspect_snapshot(raw)
    a.out.mkdir(parents=True,exist_ok=False)
    client=Local(a.out) if a.local else Replay(a.replay) if a.replay else None
    historical=a.replay and read(a.replay/"review.json")["version"]==TRIAL_VERSION
    run=review(raw,client,guard_order=not historical)
    if a.replay:
        require(not client.invalid and not client.records,"unmatched wire")
        proto.guard(run,read(a.replay/"review.json"))
        require(report(run).encode()==(a.replay/"report.md").read_bytes(),"report drift")
    write(a.out,run)
    print(a.out/"report.md")
    return 0 if run["finalized"] else 1


if __name__=="__main__":
    raise SystemExit(main())
