"""Offline checks by default. The local model and its exact replay are opt-in."""
import argparse
from pathlib import Path

from focused import FocusedReview, VERSION, proto, require
from agent import Local, render, save
from filter_paths import inspect_snapshot
from lce_specguard09r1.evidence import make_card
from run import Replay, read


class Offline:
    mode = "offline-rule"

    def respond(self, *args):
        raise AssertionError("no inference in offline mode")


def screen(raw):
    engine = FocusedReview(raw, Offline())
    result = {k: engine.run[k] for k in ("version", "catalogVersion", "mode", "inputSha256",
        "readOnly", "executed", "official", "ready", "filterCheck")}
    result.update(items=[], errors=[])
    for i, net in enumerate(sorted(engine.view.nets), 1):
        try:
            t = dict(id=f"N{i}", net=net, facts=make_card(engine.view, net))
            result["items"].extend(engine.rating_rows(t))
        except ValueError as exc:
            result["errors"].append(dict(net=net, reason=str(exc)))
    return result


def overview(check, rows):
    lines = ["## 逐负载输入滤波", "", "|电源网|负载脚|回流网|匹配电容|规则筛查|",
             "|---|---|---|---|---|"]
    for path in check["paths"]:
        for load in path["loads"]:
            state = {"present": "有滤波路径", "missing": "缺少滤波路径", "unknown": "待查"}[load["state"]]
            if load["reason"]:
                state += " " + load["reason"]
            lines.append(f"|{path['net']}|{load['at']}|{load['returnNet'] or '待查'}|"
                         f"{', '.join(load['matched']) or '—'}|{state}|")
    lines += ["", "## 逐颗耐压", "", "项目门槛按网名映射电压的 1.5 倍计算，等于门槛算达标。"
              "仅列出有供电脚和已知轨电压的网络。未绑定回流的电容需先确认两端电压。", "",
              "|网络|电容脚|关联供电脚|额定值与门槛|规则筛查|证据|", "|---|---|---|---|---|---|"]
    for x in rows:
        q = x["source"]
        v = q["valueV"]
        value = "未知，门槛" if v is None else f"{v:g} V " + ("<" if v < x["thresholdV"] else "≥")
        state = {"LOW_RATING": "低于门槛", "RATING_SUFFICIENT": "达到门槛", "RATING_UNKNOWN": "待查"}[x["screen"]]
        source = q.get("source") or {}
        link = q["status"]
        if source.get("url"):
            link = f"[{link}]({source['url']})"
        lines.append(f"|{x['net']}|{x['at']}|{', '.join(x['supplyPins']) or '—'}|"
                     f"{value} {x['thresholdV']:g} V|{state}|{x['parent']}/{x['citation']} "
                     f"{q['identity']['manufacturerPart'] or '料号不全'} {link}|")
    return lines


def report(data):
    if data["mode"] == Offline.mode:
        lines = ["# 电源检查结果", "", "本次仅运行离线规则，未调用模型、未修改设计。"
                 "原始端点、规格表位置及原件哈希见同目录 checks.json。", ""]
        if data["errors"]:
            lines.extend(f"- {e['net']} 取证失败，需人工核查。{e['reason']}" for e in data["errors"])
            lines.append("")
        lines += overview(data["filterCheck"], data["items"])
        return "\n".join(lines) + "\n"
    lines = ["# 09 定向复核", "", "只读审查，未修改设计。下表单列规则筛查，模型回答和依据见后文。", ""]
    lines += overview(data["filterCheck"], [x for r in data["ratings"].values() for x in r["items"]])
    lines += ["", "## 模型回答来源", "", "下表保留未参与复核的首答。复核失败的对象不沿用有争议的首答。", "",
              "|网络|对象|采纳轮次|回答|证据核对|", "|---|---|---|---|---|"]
    source = {"first": "首答", "second": "复答", None: "无有效回答"}
    for t in data["tools"]:
        if "answerSource" not in t:
            continue
        final = {a["at"]: (a["verdict"], s) for a, s in zip(t["final"], t["finalChecks"])}
        for load in t["facts"]["inputFilterPath"]["loads"]:
            at = load["at"]
            v, state = final.get(at, ("—", "待查"))
            lines.append(f"|{t['net']}|{at}|{source[t['answerSource'].get(at)]}|{v}|{state}|")
    for net, rec in data["ratings"].items():
        for at, state in rec["final"].items():
            v = rec["answers"].get(at, {}).get("verdict", "—")
            lines.append(f"|{net}|{at}|{source[rec['answerSource'].get(at)]}|{v}|{state}|")
    return "\n".join(lines) + "\n\n" + render(data).replace("# 09 逐负载审查", "## 审查明细", 1)


def replay(raw, folder):
    saved = read(folder / "review.json")
    require(saved["version"] == VERSION and saved["finalized"], "expected a completed focused review")
    client = Replay(folder)
    run = FocusedReview(raw, client).review()
    require(not client.records and not client.invalid, "unmatched wire records")
    proto.guard(run, saved)
    require(report(run) == (folder / "report.md").read_text(encoding="utf8"), "report mismatch")
    return run


def write(folder, data):
    save(folder / ("checks.json" if data["mode"] == Offline.mode else "review.json"), data)
    with (folder / "report.md").open("x", encoding="utf8", newline="\n") as f:
        f.write(report(data))


def main(argv=None):
    p = argparse.ArgumentParser(description="09 定向复核，默认离线规则检查")
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--local", action="store_true", help="串行调用固定本机模型")
    mode.add_argument("--replay", type=Path, help="离线复算本版本已完成的本机审查")
    a = p.parse_args(argv)
    raw = a.input.read_bytes()
    if a.local:
        inspect_snapshot(raw)
        a.out.mkdir(parents=True, exist_ok=False)
        data = FocusedReview(raw, Local(a.out)).review()
    else:
        data = replay(raw, a.replay) if a.replay else screen(raw)
        a.out.mkdir(parents=True, exist_ok=False)
    write(a.out, data)
    print(a.out / "report.md")
    return 0 if data.get("finalized", not data.get("errors")) else 1


if __name__ == "__main__":
    raise SystemExit(main())
