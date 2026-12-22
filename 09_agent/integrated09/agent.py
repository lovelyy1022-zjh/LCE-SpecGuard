"""SpecGuard 09. Load-aware R2 Review with local, verified evidence."""
import json
import sys
import time
from pathlib import Path

from materials import Manufacturer, HERE

ROOT = HERE.parent
sys.path[:0] = [str(ROOT / "filter09"), str(ROOT.parent / "src")]
from filter_paths import inspect_snapshot, unique_object, check_claim, check_load, candidates
from lce_specguard.facts08 import supply_input_pins
from lce_specguard09r1 import protocol as proto
from lce_specguard09r1.evidence import require, connections, legacy, digest, save
from lce_specguard09r2.review09 import Review as R2Review

VERSION = "09.integrated.1"
FILTER = ("Inspect every load on this input rail. For each supply pin cite its endpoint once. "
          "Match the opposite terminal of each two-pin capacitor to that same IC's return net. "
          "A different IC's return cannot substitute. No capacitance window. "
          "Report count 0 and missing_input_capacitor for no matching path, 1+ and BYPASS_PRESENT "
          "for at least one match, or ? and evidence_missing for an ambiguous return. "
          "Use the load order given. A floating or same-rail end cannot filter.")


def filter_request(view, path, second=False):
    loads = [dict(supply=row["at"], pin=row["pinName"],
                  returns=[dict(at=p["at"], pin=p["pinName"], net=p["net"]) for p in row["returnPins"]])
             for row in path["loads"]]
    caps = [dict(ref=c["ref"], terminals=c["pins"]) for c in path["capacitors"]]
    facts = dict(rail=path["net"], entries=path["entry"], loads=loads, capacitors=caps)
    shape = dict(rail="s", entries=["s"], loads=[dict(supply="s", pin="s", returns=[proto.PIN])],
                 capacitors=[dict(ref="s", terminals=[dict(at="s", net="?")])])
    if second:
        # Read from the circuit, never send the comparator, first answer or a correction label.
        refs = {row["supply"].split(".")[0] for row in loads} | {c["ref"] for c in caps}
        facts["pins"] = [p for ref in sorted(refs) for p in connections(view, ref)]
        shape["pins"] = [proto.PIN]
    proto.check(facts, shape)
    pins = sorted(proto.symbol(p) for p in view.net_members(path["net"]))
    require(0 < len(loads) <= 4, "input response would exceed token budget")
    fields = {}
    for i in range(1, len(loads)+1):
        fields[f"at{i}"] = pins
        fields[f"count{i}"] = ["0", "1+", "?"]
        fields[f"verdict{i}"] = legacy.CHOICES["input"]
    return dict(model=legacy.EXPECTED_MODEL, options=dict(legacy.OPTIONS), stream=False, think=False,
                format=legacy.schema(**fields), messages=[
                    dict(role="system", content=FILTER),
                    dict(role="user", content=json.dumps(facts, ensure_ascii=False, separators=(",", ":")))])


def unpack(answer, path):
    return [{k: answer[k+str(i)] for k in ("at", "count", "verdict")}
            for i in range(1, len(path["loads"])+1)]


def compare(answers, path):
    errors = []
    for obj in answers:
        status = check_claim(path, obj)
        if sum(a["at"] == obj["at"] for a in answers) != 1:
            status = "duplicate"
        if status == "unresolved" and (obj["verdict"], obj["count"]) != ("evidence_missing", "?"):
            status = "conflict"
        errors.append(status)
    return errors


class Review(R2Review):
    def __init__(self, raw, client, library=None):
        screening = inspect_snapshot(raw)
        self.paths = {p["net"]: p for p in screening["paths"]}
        super().__init__(legacy.SnapshotSource(json.loads(raw, object_pairs_hook=unique_object)),
                         client, library or Manufacturer())
        self.run.update(version=VERSION, inputSha256=digest(raw), official=False, filterCheck=screening)

    def ask_filter(self, t, second=False):
        label = t["id"] + ("_reanswer" if second else "")
        path = self.paths[t["net"]]
        req = filter_request(self.view, path, second)
        proto.guard(req, filter_request(self.view, path, second))
        require(len(self.run["requests"]) < legacy.LIMIT*4+1 and
                time.monotonic()-self.start < legacy.SECONDS, "budget exhausted")
        record = dict(label=label, phase="again" if second else "first", parent=t["id"], request=req)
        self.run["requests"].append(record)
        try:
            raw = record["raw"] = self.client.respond(req, label)
            answer = record["parsed"] = legacy.decode(raw, req["format"])
            return unpack(answer, path)
        except Exception as exc:
            record["error"] = repr(exc)
            raise

    def fail(self, t, stage, exc):
        if stage == "net" and t["net"] in self.paths:
            self.run["failures"].append(dict(parent=t["id"], stage=stage, error=repr(exc)))
            self.run["unresolved"].append(t["id"])
            for row in self.paths[t["net"]]["loads"]:
                self.pending(t, row["at"], "incomplete-response")
        else:
            super().fail(t, stage, exc)

    def pending(self, t, at, reason):
        self.run["pending"].append(dict(parent=t["id"], at=at, net=t["net"], reason=reason,
                                        nextStep="核对该供电脚的回流脚与输入电容两端。"))

    def diagnose(self, t):
        net, card = t["net"], t["facts"]
        require((net in self.paths) == bool(card["inputFilterPath"]["applies"]), "input role mismatch")
        if net not in self.paths:
            return super().diagnose(t)
        path = self.paths[net]
        # Never reuse the old union of all global and local ground nets.
        card["returnNets"] = sorted({x["returnNet"] for x in path["loads"] if x["returnNet"]})
        card["inputFilterPath"] = dict(applies=True, entry=path["entry"], loads=path["loads"],
                                       returnNets=card["returnNets"])
        card.pop("capacitorScreening", None)
        first = t["first"] = self.ask_filter(t)
        self.run["reviews"][net] = first
        final = first
        checks = t["firstChecks"] = compare(first, path)
        if any(c not in ("consistent", "unresolved") for c in checks):
            rc = t["recheck"] = dict(state="incomplete", conflicts=checks, second=None)
            req = filter_request(self.view, path, True)
            rc["call"] = dict(tool="component_pins", net=net, parent=t["id"],
                              result=json.loads(req["messages"][1]["content"])["pins"])
            final = rc["second"] = self.ask_filter(t, True)
            checks = rc["remaining"] = compare(final, path)
            rc["state"] = "consistent" if set(checks) == {"consistent"} else "unresolved"
        t.update(final=final, finalChecks=checks)
        if set(checks) != {"consistent"}:
            self.run["unresolved"].append(t["id"])
        for row in path["loads"]:
            matches = [(a, c) for a, c in zip(final, checks) if a["at"] == row["at"]]
            if len(matches) != 1 or matches[0][1] != "consistent":
                self.pending(t, row["at"], matches[0][1] if matches else "unanswered")
                continue
            answer = matches[0][0]
            if answer["verdict"] == "missing_input_capacitor":
                ref, pin = row["at"].split(".", 1)
                self.run["findings"].append(dict(id=t["id"]+"_"+row["at"], parent=t["id"], net=net,
                    category=answer["verdict"], evidence=row["at"], confirmed=True,
                    designator=ref, pin=pin, message=answer["verdict"]))

    def rate(self, t):
        net = t["net"]
        if net in self.paths:
            loads = self.paths[net]["loads"]
        else:
            caps = candidates(self.view, net)
            loads = [check_load(self.view, net, load, caps) for load in supply_input_pins(self.view, net)]
        matched = {ref for row in loads for ref in row["matched"]}
        base = self.lib

        class OnRail:
            def lookup(self, comp):
                result = base.lookup(comp)
                if comp["designator"] not in matched:
                    return dict(result, status="unbound-return", valueV=None, manufacturerVerified=False)
                return result

        self.lib = OnRail()
        try:
            super().rate(t)
            for item in self.run["ratings"].get(net, {}).get("items", []):
                item["supplyPins"] = sorted(row["at"] for row in loads if item["ref"] in row["matched"])
        finally:
            self.lib = base

    def review(self):
        run = super().review()
        for net, rec in run["ratings"].items():
            for item in rec["items"]:
                if rec["final"][item["at"]] == "LOW_RATING":
                    at = item["at"]
                    run["findings"].append(dict(id=rec["parent"]+"_"+at, parent=rec["parent"], net=net,
                        category="insufficient_voltage_derating", designator=item["ref"],
                        pin=at.split(".", 1)[1], evidence=at, confirmed=True, message="LOW_RATING"))
        return run


class Local:
    mode = "local-single"

    def __init__(self, folder):
        self.client = legacy.Local(folder)

    def respond(self, request, label):
        response = self.client.request("chat", request, label)
        require(response.get("done") is True, "incomplete model response")
        return response["message"]["content"]


def render(run):
    show = lambda data: json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    lines = ["# 09 逐负载审查", "", f"来源 {run['mode']}，流程完成 {run['finalized']}，"
             f"待查 {len(run['pending'])} 项，未执行任何设计操作。", "",
             "只读项目筛查。耐压门槛为工作电压的 1.5 倍，工作电压来自项目网名映射。", ""]
    for path in run["filterCheck"]["paths"]:
        lines += [f"## 输入滤波 {path['net']}", "", f"入口 {show(path['entry'])}"]
        for cap in path["capacitors"]:
            lines.append(f"- 电容 {cap['ref']} {show(cap['pins'])}")
        for row in path["loads"]:
            lines.append(f"- {row['at']} 回流 {show(row['returnPins'])}，规则 {row['state']}，"
                         f"匹配 {show(row['matched'])}，对端不符 {show(row['otherReturns'])}。")
        lines.append("")
    for net, rec in run["ratings"].items():
        lines += [f"## {rec['parent']} 耐压 {net}", ""]
        for x in rec["items"]:
            at, q = x["at"], x["source"]
            lines += [f"- {at} {q['identity']['manufacturerPart']} {x['citation']}，{q['status']}，"
                      f"额定 {q['valueV'] if q['valueV'] is not None else '未知'} V，门槛 {x['thresholdV']} V，"
                      f"规则 {x['screen']}，最终 {rec['final'][at]}。",
                      f"  - 首答 {show((rec.get('first') or {}).get(at))}，复答 {show((rec.get('second') or {}).get(at))}",
                      f"  - 出处 {show(q['source'])}"]
    for key in ("findings","pending","proposals","validation","rejected","failures"):
        lines += ["", "## "+dict(findings="确认与未确认发现", pending="待查", proposals="提案", validation="预检",
                                 rejected="拒绝", failures="异常")[key], ""] + ["- "+show(x) for x in run[key]]
    lines += ["", "## 逐网回答与复核", ""]
    for t in run["tools"]:
        lines += [f"- {t['id']} {t['net']} 首答 {show(t.get('first'))}，复核 {show(t.get('recheck'))}，"
                  f"最终 {show(t.get('final'))}，动作 {t.get('action','无')}。"]
    return "\n".join(lines)+"\n"


def write_run(folder, run):
    save(folder / "review.json", run)
    with (folder / "report.md").open("x", encoding="utf8", newline="\n") as f:
        f.write(render(run))
