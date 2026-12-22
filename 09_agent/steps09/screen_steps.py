"""Post-trial read-only electrical cross-check. No labels, model client or auto-repair."""
import argparse
from pathlib import Path

from staged import StagedReview, legacy, make_card, missing_evidence
from review_focus import Offline
from agent import save


def inspect_net(view, card, task):
    bus = task == "bus"
    row = dict(net=card["net"], task=task, pins=sorted(card["icPins" if bus else "supplyPins"]),
               state="pending", alert=None, parts=[])
    gap = missing_evidence(view,card,task)
    if gap:
        return dict(row, reason=gap)
    if bus:
        rail = legacy.resolve_role(card,"supply")
        lo, hi = card["thresholds"]["pullupRangeOhms"]
        row.update(destination=rail, unit="ohm", limits=[lo,hi])
        parts = card["resistors"]
        if len({p["ref"] for p in parts}) != len(parts) or any(
                sum(at.split(".")[0]==p["ref"] for at in card["pins"])!=1 for p in parts):
            return dict(row, reason="ambiguous-resistor-wiring")
        for p in parts:
            row["parts"].append(dict(ref=p["ref"],value=p["ohms"],other=p["other"],
                matches=p["other"]==[rail] and lo<=p["ohms"]<=hi))
        if not parts:
            row["alert"] = "missing_pullup"
        elif not all(p["matches"] for p in row["parts"]):
            row["alert"] = "bad_resistor"
    else:
        cap = card["capacitorScreening"]
        ground, = cap["referenceNets"]
        row.update(destination=ground,unit="nF",limits=card["thresholds"]["decouplingWindowNF"])
        for p in cap["perCapacitor"]:
            if len(p["to"]) != 1 or not p["to"][0] or p["nF"] is None:
                return dict(row, reason="incomplete-capacitor")
            row["parts"].append(dict(ref=p["ref"],value=p["nF"],other=p["to"],
                matches=bool(p["withinWindow"] and ground in p["crossesReturnNet"])))
        if not any(p["matches"] for p in row["parts"]):
            row["alert"] = "missing_decoupling"
    return dict(row, state="review" if row["alert"] else "pass")


def screen(raw):
    engine = StagedReview(raw,Offline())
    rows = []
    for net in sorted(engine.view.nets):
        card = make_card(engine.view,net)
        task = legacy.classify(card)
        if task in ("bus","power") and net not in engine.paths:
            rows.append(inspect_net(engine.view,card,task))
    return dict(mode="rule-only", inputSha256=engine.run["inputSha256"], readOnly=True,
                executed=False, ready=False, rows=rows)


def report(data):
    lines = ["# 上拉与去耦电气证据", "", "仅按项目阈值筛查，未调用模型或修改设计。"
             "缺少关键证据的网络列为待查。上拉逐颗核对，去耦要求至少一颗跨接回流且容量达标。", "",
             "|网络|芯片脚|对端及范围|候选元件|筛查结果|", "|---|---|---|---|---|"]
    names = {"missing_pullup":"缺上拉","bad_resistor":"上拉连接或阻值异常",
             "missing_decoupling":"缺少合格去耦"}
    for x in data["rows"]:
        rule = (f"{x['destination']}，{x['limits'][0]:g}–{x['limits'][1]:g} {x['unit']}"
                if "limits" in x else "待查")
        parts = "，".join(f"{p['ref']} {p['value']:g} {x['unit']} → {p['other'][0]}"
                         for p in x["parts"]) or "—"
        state = "待查 "+x["reason"] if x["state"]=="pending" else names.get(x["alert"],"符合")
        lines.append(f"|{x['net']}|{', '.join(x['pins'])}|{rule}|{parts}|{state}|")
    if not data["rows"]:
        lines.append("\n没有适用的总线或板载供电网。")
    return "\n".join(lines)+"\n"


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="只读上拉与去耦证据检查")
    p.add_argument("--input",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    args = p.parse_args()
    data = screen(args.input.read_bytes())
    args.out.mkdir(parents=True,exist_ok=False)
    save(args.out/"checks.json",data)
    with (args.out/"report.md").open("x",encoding="utf8",newline="\n") as f:
        f.write(report(data))
    print(args.out/"report.md")
