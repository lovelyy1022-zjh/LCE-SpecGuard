"""Read-only staged circuit review, with the existing reviewer for other tasks."""
import argparse
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "focused09"))
from focused import (FocusedReview, legacy, question, proto, require, conflicts,
                     missing_evidence, PENDING)
from review_focus import make_card, inspect_snapshot, Local, Replay, read
from agent import write_run

VERSION = "09.staged.1"
LABELS = {
    "bus": {"缺失": "missing_pullup", "异常": "bad_resistor",
            "正常": "compliant:pullup_present", "未知": "unknown"},
    "power": {"缺失": "missing_decoupling", "正常": "BYPASS_PRESENT", "未知": "evidence_missing"},
}


def bucket(n):
    return str(n) if n < 2 else "2+"


def stage_request(card, step, answers):
    task = legacy.classify(card)
    bus = task == "bus"
    require(task in LABELS and not card["inputFilterPath"]["applies"], "wrong task")
    pins = sorted(set(card["icPins" if bus else "supplyPins"]) & set(card["pins"]))
    require(pins, "no IC anchor")
    net = card["net"]
    if step == "anchor":
        return question("选择一个待检查的芯片" + ("总线脚" if bus else "供电脚") +
                        "。从给出的引脚列表中原样抄写一个编号。",
                        dict(net=net, pins=pins), dict(net="s", pins=["s"]), legacy.schema(at=pins))
    at = answers["anchor"]["at"]
    require(at in pins, "foreign anchor")
    key = "resistors" if bus else "caps"
    parts = proto.project(card)[key]
    if step == "count":
        return question("只数列表中" + ("电阻" if bus else "电容") +
                        "的位号。空列表选0，一个选1，两个或更多选2+。不判断数值是否合格。",
                        dict(net=net, at=at, parts=[x["ref"] for x in parts]),
                        dict(net="s", at="s", parts=["s"]), legacy.schema(count=["0","1","2+"]))
    require(step == "decide", "invalid stage")
    count = answers["count"]["count"]
    require(count in ("0","1","2+"), "invalid count")
    data = dict(net=net, at=at, count=count, parts=parts)
    shape = dict(net="s", at="s", count="s", parts=proto.CONNECTIONS[key])
    if bus:
        data.update(supply=legacy.resolve_role(card, "supply"), rangeOhms=card["thresholds"]["pullupRangeOhms"])
        shape.update(supply="s", rangeOhms=["n"])
        prompt = ("判断总线上拉。count 是电阻数量，other 是另一端的网络。"
                  "没有电阻（count=0）选缺失。有电阻但另一端不是 supply，或阻值 ohms 超出 rangeOhms 闭区间，选异常。"
                  "所有电阻均接 supply 且阻值在范围内选正常。信息不足选未知。")
    else:
        returns = card["capacitorScreening"]["referenceNets"]
        require(len(returns) == 1, "ambiguous return")
        data.update(ground=returns[0], rangeNF=card["thresholds"]["decouplingWindowNF"])
        shape.update(ground="s", rangeNF=["n"])
        prompt = ("判断电源去耦。count 是电容数量，other 是另一端的网络。"
                  "没有电容（count=0）选缺失。至少一颗电容的另一端接 ground 且容量 nF 在 rangeNF 闭区间内才选正常。"
                  "只有过大、过小或接错网络的电容也选缺失。不累加容量。信息不足选未知。")
    return question(prompt, data, shape, legacy.schema(result=list(LABELS[task])))


class StagedReview(FocusedReview):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.run["version"] = VERSION

    def action(self, t, op):
        t["action"] = "report_only"

    def stage(self, t, step):
        log = self.run["requests"]
        label = t["id"] + "_" + step
        require(not any(r["label"] == label for r in log), "duplicate step")
        require(len(log) < legacy.LIMIT*4+1 and time.monotonic()-self.start < legacy.SECONDS, "budget")
        req = stage_request(t["facts"], step, t["steps"])
        proto.guard(req, stage_request(t["facts"], step, t["steps"]))
        row = dict(label=label, parent=t["id"], phase=step, request=req)
        log.append(row)
        row["raw"] = self.client.respond(req, label)
        row["parsed"] = legacy.decode(row["raw"], req["format"])
        return row["parsed"]

    def diagnose(self, t):
        card, net = t["facts"], t["net"]
        task = legacy.classify(card)
        if task not in LABELS or net in self.paths:
            return super().diagnose(t)
        gap = missing_evidence(self.view, card, task)
        if gap:
            self.run["reviews"][net] = None
            self.run["unresolved"].append(t["id"])
            self.run["pending"].append(dict(parent=t["id"], net=net, reason=gap,
                                            nextStep="核对器件连接和供电回流。"))
            return
        steps = t["steps"] = {}
        for name in ("anchor", "count", "decide"):
            steps[name] = self.stage(t, name)
        at, count = steps["anchor"]["at"], steps["count"]["count"]
        verdict = LABELS[task][steps["decide"]["result"]]
        final = t["final"] = dict(at=at, count=count, verdict=verdict)
        self.run["reviews"][net] = final
        # Validate after the last reply. Never substitute a rule answer for a failed model decision.
        issues = t["issues"] = conflicts(card, final)
        parts = card["resistors" if task == "bus" else "capacitors"]
        if count != bucket(len(parts)):
            issues.append("component-count-mismatch")
        if issues or verdict in PENDING:
            self.run["unresolved"].append(t["id"])
            self.run["pending"].append(dict(parent=t["id"], net=net, at=at,
                reason=",".join(issues) or verdict, nextStep="核对引脚、数量和阻容值。"))
        if verdict in legacy.CATEGORIES:
            ref, pin = at.split(".", 1)
            self.run["findings"].append(dict(id=t["id"], category=legacy.CATEGORIES[verdict],
                net=net, evidence=at, confirmed=not issues, designator=ref, pin=pin, message=verdict))


class Baseline(FocusedReview):
    def action(self, t, op):
        t["action"] = "report_only"


def targets(raw, client, arm):
    """Score just bus and power. Do not spend calls on unrelated tasks or repair planning."""
    engine = {"old": Baseline, "new": StagedReview}[arm](raw, client)
    run = engine.run
    nets = sorted(engine.view.nets)
    require(0 < len(nets) <= legacy.LIMIT, "net budget")
    for i, net in enumerate(nets, 1):
        card = make_card(engine.view, net)
        if legacy.classify(card) not in LABELS or net in engine.paths:
            continue
        t = dict(id=f"N{i}", net=net, facts=card)
        run["tools"].append(t)
        try:
            engine.diagnose(t)
        except Exception as exc:
            engine.fail(t, "net", exc)
            if isinstance(exc, OSError):
                break
    run["finalized"] = bool(run["tools"]) and not run["failures"]
    run["unresolvedCount"] = len(run["unresolved"])
    return run


def main():
    parser = argparse.ArgumentParser(description="只读审查上拉与去耦")
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--local", action="store_true")
    mode.add_argument("--replay", type=Path)
    parser.add_argument("--full", action="store_true", help="另查滤波、耐压及其他网络")
    args = parser.parse_args()
    raw = args.input.read_bytes()
    inspect_snapshot(raw)
    args.out.mkdir(parents=True, exist_ok=False)
    client = Local(args.out) if args.local else Replay(args.replay)
    run = StagedReview(raw, client).review() if args.full else targets(raw, client, "new")
    if args.replay:
        require(not client.records and not client.invalid, "unmatched transcript")
        proto.guard(run, read(args.replay/"review.json"))
    write_run(args.out, run)
    print(args.out / "report.md")
    return 0 if run["finalized"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
