# -*- coding: utf-8 -*-
"""09 模型有界自主复核（任务书 09 §3.B）。

08 的教训
    - 555 的 VBUS 网上 ``capacitorCount: 0``，模型仍答 ``BYPASS_PRESENT``；
    - 缺陷板 C1 的额定值没有可靠证据，模型仍答 ``RATING_SUFFICIENT``。

两件事都不是「模型不会答题」，而是**模型没有机会发现自己与电路事实矛盾**。09 因此
加一条**有界**的复核流程，而不是把答案直接告诉模型：

    首答（first）
        ↓ 程序检测「与现场事实直接冲突」的触发条件（预先声明的有限清单）
    一次补充取证（evidence）
        ↓ 模型自选一个只读工具，程序返回**跟当前对象对应的真实证据**
    复答（second）
        ↓ 记录首答、取证依据、复答、分歧与最终状态

硬约束（逐条对应任务书）
    1. **只有一次**复核：``MAX_CLARIFICATIONS = 1``。不存在「答错再问直到命中」的
       循环——第二次仍矛盾就如实记为冲突，交人工。
    2. **不告诉模型答案**：澄清消息只给可核对的具体事实（成员、电容清单、路径、
       额定值字段、原件位置），不给正确标签、应选动作或评分反馈。
    3. **工具必须真返回当前对象的证据**：``spec_locate`` 查的是本网电容的身份，
       ``supply_path`` 给的是本网的入口/负载/回流端，不是预设的思考过程文本。
    4. **失败如实降级**：无依据、超限、解析失败或超时都记 ``degraded``，
       缺项不算完成，也不拿首答冒充复答。

通道分离（沿用 08 口径）
    - ``reviews``        首答（模型原始判断）
    - ``recheck``        复核轨迹（触发原因、工具调用与结果、复答、分歧、最终状态）
    - ``findings``       最终用户结论（评分只读这里）
    - ``pendingFindings`` 待查（缺证/证据不足，不计命中也不计误报）
    - ``ruleScreenings`` 规则筛查（不计模型命中）
"""
from __future__ import annotations

import http.client
import json
import time
from pathlib import Path

from lce_specguard.agent_loop import SnapshotSource
from lce_specguard.evidence_gate import (ContextView, gate_plan, is_capacitor,
                                         is_connector, is_ic, is_resistor)
from lce_specguard.facts08 import (DECOUPLING_MAX_NF, DECOUPLING_MIN_NF,
                                   DERATING_FACTOR, PULLUP_POLICY_OHMS,
                                   PULLUP_RANGE_OHMS, inference_facts, screening)
from lce_specguard.local_model import EXPECTED_DIGEST, EXPECTED_MODEL
from lce_specguard.review08 import (CATEGORIES, PENDING, REPAIR_OPS, REPORT_ONLY,
                                   classify, contradictions, extra_checks,
                                   normalize, params, details, resolve_role,
                                   rating_contradictions, _cap_member, _cap_pos,
                                   action_protocol, FOLLOWUP, NEXT, SPECIFY)

from . import SCHEMA_VERSION
from .facts09 import (DECOUPLING_WINDOW_SCOPE, INPUT_FILTER_PATH_RULE,
                      compare_with_project_threshold, component_two_pin_facts,
                      input_filter_path_facts, net_power_facts,
                      spec_field_allowlist)
from .spec_store import (LEVEL_VERIFIABLE, PARAMETER_RATED_VOLTAGE, SpecStore,
                         identity_of_component, spec_layers)

#: 09 冻结的推理选项（与 08 同 seed/temperature/think；num_predict 略放宽以容纳
#: 复核阶段的工具选择 JSON。改动必须换协议版本并另建批次。）
OPTIONS = {"temperature": 0, "seed": 42, "num_predict": 200, "num_ctx": 3584}
LIMIT = 64
SECONDS = 1800
TIMEOUT = 120
PROTOCOL_VERSION = "09.1"

#: 单网最多复核次数（任务书 09 §3.B.2：只允许一次补充取证与复核）
MAX_CLARIFICATIONS = 1
#: 单次复核里模型可请求的只读工具上限
MAX_EVIDENCE_TOOLS = 1

#: 复核触发条件（预先声明，不在运行中临时加）
TRIGGERS = {
    "endpoint-not-on-net": "结论引用的端点不在本网成员里（声明存在器件却无相符端点）",
    "rating-missing-but-sufficient": "额定值缺失却断言足够",
    "rating-sufficient-but-low": "存在低于阈值的已知额定值却断言足够",
    "input-filter-claim-conflict": "输入滤波结论与本网电容路径事实矛盾",
    "decoupling-claim-conflict": "去耦结论与本网逐颗电容事实矛盾",
    "pullup-claim-conflict": "上拉结论与本网电阻事实矛盾",
    "cross-domain-without-direction": "称确认跨压但缺双侧供电域或方向证据",
    "cross-domain-same-domain": "称确认跨压但两侧已知供电域相同",
    "missing-evidence-claim-conflict": "称证据缺失但本网没有缺失字段",
}

#: 复核后可请求的只读工具（全部只读、全部返回当前对象的真实证据）
EVIDENCE_TOOLS = ("net_members", "supply_path", "component_pins", "spec_locate")

SYSTEM = (
    "Review one net of a schematic. Preserve all connections. Submit exactly one final "
    "verdict and cite one pin of this net as at. All numbers in the facts carry explicit "
    "units and a source field. null means unknown and must never be treated as zero. "
    "missingFields lists what the evidence does not contain: an unknown value is not a pass."
)

INPUT = (
    "Connector-fed input rail that powers IC supply pins. Input filtering means at least "
    "one capacitor on THIS net whose other end is one of inputFilterPath.returnNets. "
    "inputFilterPath.trueInputCapacitors is that list. "
    "Copy the list length into count first: an empty list means count is \"0\", a "
    "non-empty list means \"1+\". "
    "Then: if count is \"0\" the net has NO input capacitor - answer "
    "missing_input_capacitor and cite one of supplyPins as at. "
    "If count is \"1+\" the input capacitor is present - answer BYPASS_PRESENT and cite "
    "one of supplyPins as at. "
    "Never answer BYPASS_PRESENT when count is \"0\": an empty list cannot be a present "
    "input capacitor. Resistors and connector pins are not capacitors. The 10..1000 nF "
    "decoupling window does not apply to this net."
)

POWER = (
    "Board-generated supply rail. Decoupling is judged per NETWORK: at least one single "
    "capacitor between this rail and its return net whose value is inside the project "
    "window given in thresholds.decouplingWindowNF (inclusive). Read "
    "capacitorScreening.perCapacitor: each entry states its nF, its nFSource, whether "
    "withinWindow is true, and which return net it crosses. A capacitor outside the window "
    "does not satisfy this check, whatever its size. If no capacitor both is withinWindow "
    "and crosses a return net, report missing_decoupling and propose add_decoupling to the "
    "return net with a value inside the window; for that repair intent cite at = one of "
    "supplyPins (an IC supply pin of this rail), not a capacitor pin. "
    "If a capacitor has nF null its value is unknown: report evidence_missing, do not pass."
)

RATING = (
    "Voltage derating check. ratingEvidence.perCapacitor lists each capacitor with ratingV "
    "and thresholdV. Decide by these three cases, in this order: "
    "(1) if any entry has ratingV that is a number BELOW its thresholdV, answer LOW_RATING; "
    "(2) otherwise, if any entry has ratingV null, the specification was never supplied so "
    "answer RATING_UNKNOWN - a null rating is missing evidence, NOT a low rating; "
    "(3) otherwise every ratingV is a number at or above thresholdV, answer "
    "RATING_SUFFICIENT. Never infer a rating from the part number. specEvidence lists what "
    "the local specification library can prove for each capacitor: when "
    "specEvidence[].verifiable is null the manufacturer specification is missing and the "
    "rating cannot be treated as known."
)

#: 复核阶段的澄清文本：**只给事实与流程**，不给正确标签、不给应选动作
CLARIFY = (
    "Your answer on this net conflicts with the field facts listed below. You may request "
    "ONE additional piece of read-only evidence about this same net, and then answer again. "
    "Choose the tool that would let you check the conflict yourself. The facts below are "
    "what the schematic actually contains; they are not a hint about the correct answer."
)

#: 复核后的复答提示：重申同一份判据，不透露首答哪里错
REANSWER = (
    "Answer the same question again for this net, now using the additional evidence you "
    "requested. Submit exactly one verdict and cite one pin of this net as at."
)

CHOICES = {
    "bus": ["missing_pullup", "compliant:pullup_present", "bad_resistor"],
    "power": ["BYPASS_PRESENT", "missing_decoupling", "LOW_RATING",
              "RATING_UNKNOWN", "evidence_missing"],
    "input": ["BYPASS_PRESENT", "missing_input_capacitor", "evidence_missing"],
    "rating": ["RATING_SUFFICIENT", "LOW_RATING", "RATING_UNKNOWN", "NA"],
    "signal": ["SAME_DOMAIN", "CROSS_DOMAIN", "INSUFFICIENT_EVIDENCE", "NA"],
    "ground": ["NA", "unknown"],
}
UNKNOWN = "unknown"
NA = "NA"

TASK_RULES = {"bus": None, "power": POWER, "input": INPUT, "rating": RATING,
              "signal": None, "ground": None}

#: 最终状态词表（任务书 09 §3.C：已确认 / 待查 / 被拒）
STATE_CONFIRMED = "confirmed"
STATE_PENDING = "pending"
STATE_REJECTED = "rejected"
STATE_DEGRADED = "degraded"


def schema(**fields):
    return {"type": "object", "properties": {
        k: {"type": "string", **({"enum": v} if v else {})} for k, v in fields.items()},
        "required": list(fields), "additionalProperties": False}


def protocol(card: dict) -> tuple[str, dict]:
    """按**事实**选协议（沿用 08 的分类函数，输入网换成路径判据）。"""
    task = classify(card)
    pins = list(card.get("pins") or {})
    if task == "bus":
        from lce_specguard.review08 import BUS
        return SYSTEM + BUS, schema(count=["0", "1", "2+"],
                                    verdict=CHOICES["bus"] + [NA, UNKNOWN], at=pins)
    if task == "power":
        return SYSTEM + POWER, schema(verdict=CHOICES["power"] + [NA, UNKNOWN], at=pins)
    if task == "input":
        return SYSTEM + INPUT, schema(count=["0", "1+"],
                                      verdict=CHOICES["input"] + [NA, UNKNOWN],
                                      at=pins)
    if task == "ground":
        from lce_specguard.review08 import GROUND
        return SYSTEM + GROUND, schema(verdict=CHOICES["ground"], at=pins)
    from lce_specguard.review08 import SIGNAL
    return SYSTEM + SIGNAL, schema(verdict=CHOICES["signal"] + [NA, UNKNOWN], at=pins)


def rating_protocol() -> tuple[str, dict]:
    return SYSTEM + RATING, schema(verdict=CHOICES["rating"])


def evidence_protocol(card: dict) -> tuple[str, dict]:
    """复核阶段第一步：模型自选**一个**只读工具（选项按本网实际对象生成）。"""
    args = ["none"] + sorted(card.get("pins") or {})
    for cap in card.get("capacitors") or []:
        if cap.get("ref") and cap["ref"] not in args:
            args.append(str(cap["ref"]))
    return CLARIFY, schema(tool=list(EVIDENCE_TOOLS) + ["none"], arg=sorted(set(args)))


def reanswer_protocol(card: dict) -> tuple[str, dict]:
    """复核阶段第二步：同一判据下重新作答（不透露首答错在哪）。"""
    task = classify(card)
    pins = list(card.get("pins") or {})
    if task == "bus":
        from lce_specguard.review08 import BUS
        return SYSTEM + BUS + REANSWER, schema(
            count=["0", "1", "2+"], verdict=CHOICES["bus"] + [NA, UNKNOWN], at=pins)
    if task == "power":
        return SYSTEM + POWER + REANSWER, schema(
            verdict=CHOICES["power"] + [NA, UNKNOWN], at=pins)
    if task == "input":
        return SYSTEM + INPUT + REANSWER, schema(
            count=["0", "1+"], verdict=CHOICES["input"] + [NA, UNKNOWN], at=pins)
    if task == "ground":
        from lce_specguard.review08 import GROUND
        return SYSTEM + GROUND + REANSWER, schema(verdict=CHOICES["ground"], at=pins)
    from lce_specguard.review08 import SIGNAL
    return SYSTEM + SIGNAL + REANSWER, schema(
        verdict=CHOICES["signal"] + [NA, UNKNOWN], at=pins)


# ================================================================ 触发条件

def conflict_details(card: dict, verdict: str, at: str) -> list[dict]:
    """列出**与现场事实冲突的具体条目**（触发复核的依据，也是澄清消息的内容）。

    返回 [{kind, facts}]：``kind`` 是触发条件名，``facts`` 是可核对的具体事实。
    这里绝不写「正确答案是什么」。
    """
    out: list[dict] = []
    pins = set(card.get("pins") or {})
    caps = card.get("capacitorScreening") or {}
    per_cap = caps.get("perCapacitor") or []
    path = card.get("inputFilterPath") or {}
    rating_ev = card.get("ratingEvidence") or {}
    rated = rating_ev.get("perCapacitor") or []
    threshold = rating_ev.get("thresholdV")
    resistors = int(card.get("resistorCount") or 0)
    dom = card.get("domainEvidence") or {}

    if at and at not in pins:
        out.append({"kind": "endpoint-not-on-net",
                    "facts": {"citedAt": at, "netMembers": sorted(pins)}})

    low = [r for r in rated if r.get("ratingV") is not None
           and threshold is not None and r["ratingV"] < threshold]
    unknown_rating = [r for r in rated if r.get("ratingV") is None]
    if verdict == "RATING_SUFFICIENT" and unknown_rating:
        out.append({"kind": "rating-missing-but-sufficient",
                    "facts": {"missingRating": [r.get("ref") for r in unknown_rating],
                              "thresholdV": threshold,
                              "specEvidence": card.get("specEvidence") or []}})
    if verdict == "RATING_SUFFICIENT" and low:
        out.append({"kind": "rating-sufficient-but-low",
                    "facts": {"belowThreshold": low, "thresholdV": threshold}})

    if path.get("applies"):
        true_caps = path.get("trueInputCapacitors") or []
        if verdict == "BYPASS_PRESENT" and not true_caps:
            out.append({"kind": "input-filter-claim-conflict",
                        "facts": {"entry": path.get("entry"),
                                  "loads": path.get("loads"),
                                  "returnNets": path.get("returnNets"),
                                  "capacitorsOnNet": path.get("capacitors"),
                                  "trueInputCapacitors": true_caps,
                                  "wrongPathCapacitors":
                                      path.get("wrongPathCapacitors"),
                                  "pathState": ("present" if true_caps
                                                else "missing")}})
        if verdict == "missing_input_capacitor" and true_caps:
            out.append({"kind": "input-filter-claim-conflict",
                        "facts": {"capacitorsOnNet": path.get("capacitors"),
                                  "trueInputCapacitors": true_caps,
                                  "returnNets": path.get("returnNets"),
                                  "pathState": "present"}})

    within_and_crossing = [c for c in per_cap
                           if c.get("withinWindow") is True
                           and set(c.get("crossesReturnNet") or [])]
    # 连接器输入网按**输入滤波路径**判，绝不套 10–1000 nF 去耦窗口；
    # 否则合格的输入 bulk 会被当成「缺去耦」，制造假冲突。
    if not path.get("applies"):
        if verdict == "BYPASS_PRESENT" and caps.get("supplyLoads") \
                and not within_and_crossing:
            out.append({"kind": "decoupling-claim-conflict",
                        "facts": {"perCapacitor": per_cap,
                                  "decouplingWindowNF": [DECOUPLING_MIN_NF,
                                                         DECOUPLING_MAX_NF],
                                  "supplyLoads": caps.get("supplyLoads"),
                                  "referenceNets": caps.get("referenceNets")}})
        if verdict == "missing_decoupling" and within_and_crossing:
            out.append({"kind": "decoupling-claim-conflict",
                        "facts": {"perCapacitor": per_cap,
                                  "qualifying": within_and_crossing,
                                  "referenceNets": caps.get("referenceNets")}})

    if verdict == "compliant:pullup_present" and resistors == 0:
        out.append({"kind": "pullup-claim-conflict",
                    "facts": {"resistorCount": resistors,
                              "resistors": card.get("resistors")}})
    if verdict == "missing_pullup" and resistors > 0:
        out.append({"kind": "pullup-claim-conflict",
                    "facts": {"resistorCount": resistors,
                              "resistors": card.get("resistors")}})

    if verdict == "CROSS_DOMAIN":
        volts = {round(float(e.get("volts")), 3)
                 for entries in (dom.get("voltsByIC") or {}).values()
                 for e in entries if e.get("volts") is not None}
        if len(volts) < 2:
            out.append({"kind": "cross-domain-without-direction",
                        "facts": {"knownDomainVolts": sorted(volts),
                                  "byIC": dom.get("byIC"),
                                  "icsWithoutDomain": dom.get("icsWithoutDomain"),
                                  "pins": dom.get("pins")}})
        elif len(volts) == 1:
            out.append({"kind": "cross-domain-same-domain",
                        "facts": {"knownDomainVolts": sorted(volts),
                                  "byIC": dom.get("byIC")}})

    if verdict == "evidence_missing" and not unknown_rating \
            and not any(c.get("nF") is None for c in per_cap):
        out.append({"kind": "missing-evidence-claim-conflict",
                    "facts": {"perCapacitor": per_cap,
                              "ratingEvidence": rating_ev,
                              "missingFields": card.get("missingFields")}})
    return out


# ================================================================ 取证工具

class EvidenceTools:
    """复核阶段的可调用只读工具：每次调用都返回**当前对象**的真实证据并记账。"""

    def __init__(self, view, card: dict, store: SpecStore) -> None:
        self.view = view
        self.card = card
        self.store = store
        self.calls: list[dict] = []

    def dispatch(self, tool: str, arg: str) -> dict:
        net = str(self.card.get("net") or "")
        entry: dict = {"tool": tool, "arg": arg, "net": net,
                       "index": len(self.calls) + 1}
        if tool == "none" or not tool:
            entry.update(ok=True, result=None,
                         note="模型选择不再取证，直接复答")
            self.calls.append(entry)
            return entry
        if tool == "net_members":
            # arg 既可以是本网成员锚点（U2.1），也可以是本网上的位号（C2）：
            # 两者都是「这个对象在本网吗」的合法问法，不能只认其中一种。
            members = self.view.net_members(net)
            member_des = {str(at).split(".")[0] for at in members}
            if arg and arg != "none" and arg not in members \
                    and arg not in member_des:
                entry.update(ok=False, error=f"{arg!r} 不是本网 {net!r} 的成员")
            else:
                # 逐成员给出「它在本网之外还接到哪些网」：电容的另一端就在这里，
                # 模型自己就能看出这颗电容到底是不是跨到了回流端。
                rows = []
                for at in sorted(members):
                    des = str(at).split(".")[0]
                    comp = self.view.components.get(des) or {}
                    others = sorted({str(p.get("net"))
                                     for p in comp.get("pins") or []
                                     if p.get("net") and str(p.get("net")) != net})
                    rows.append({
                        "at": at,
                        "pinName": (self.card.get("pins") or {}).get(at),
                        "designator": des,
                        "kind": ("capacitor" if is_capacitor(comp) else
                                 "resistor" if is_resistor(comp) else
                                 "connector" if is_connector(des, comp) else
                                 "ic" if is_ic(des, comp) else "other"),
                        "otherNets": others,
                    })
                entry.update(ok=True, result={
                    "net": net,
                    "members": rows,
                    "returnNets": (self.card.get("inputFilterPath") or {})
                                  .get("returnNets"),
                    "reference": f"input.json:net={net}"})
        elif tool == "supply_path":
            entry.update(ok=True, result={
                "net": net,
                "power": net_power_facts(self.view, net),
                "inputFilterPath": input_filter_path_facts(self.view, net),
                "reference": f"input.json:net={net}:supply-and-return"})
        elif tool == "component_pins":
            facts = component_two_pin_facts(self.view, arg)
            entry.update(ok=bool(facts.get("ok")), result=facts,
                         reference=f"input.json:component={arg}",
                         error=None if facts.get("ok") else facts.get("error"))
        elif tool == "spec_locate":
            comp = self.view.components.get(arg)
            if not comp:
                entry.update(ok=False, error=f"器件 {arg!r} 不存在",
                             reference=f"spec:{arg}")
            else:
                layer = spec_layers(comp, self.store)
                entry.update(ok=True, result={
                    "designator": arg,
                    "identity": layer["identity"],
                    "query": layer["query"],
                    "allowedSpecFields": spec_field_allowlist(layer),
                    "missing": layer["missing"],
                    "conflicts": layer["conflicts"],
                    "versions": layer["versions"],
                    "nextStep": layer["nextStep"],
                    "reference": f"spec-store:{layer['query'].get('callIndex')}",
                }, reference=f"spec:{arg}")
        else:
            entry.update(ok=False, error=f"未知工具 {tool!r}")
        self.calls.append(entry)
        return entry


def clarification_message(conflicts: list[dict], card: dict) -> dict:
    """澄清阶段的用户消息：**只有事实**，不含正确标签/应选动作/评分反馈。

    刻意**不**重复任务判据文本：判据已经在首答的系统提示里，紧跟着「你的结论
    与事实冲突」再说一遍判据，等于把该选哪个标签提示出来。
    """
    return {
        "net": card.get("net"),
        "question": classify(card),
        "conflictsWithFieldFacts": [
            {"conflict": c["kind"], "facts": c["facts"]} for c in conflicts],
        "thresholds": card.get("thresholds"),
        "note": ("The entries above are what the schematic actually contains and what "
                 "the project screening thresholds are. They are field facts only: "
                 "decide the verdict yourself."),
    }


# ================================================================ 模型客户端

class Local:
    """固定回环直连：无代理、无重定向、无重试、串行（与 08 同口径，独立选项）。"""

    def __init__(self, path):
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True)
        self.calls: list[dict] = []
        self.deadline = time.monotonic() + SECONDS
        self.identity = self.request("tags", None, "identity")
        if not any(m["name"] == EXPECTED_MODEL and m["digest"] == EXPECTED_DIGEST
                   for m in self.identity["models"]):
            raise RuntimeError("Model digest mismatch")

    def request(self, url, payload, label):
        start = time.monotonic()
        remaining = self.deadline - start
        if remaining <= 0 or len(self.calls) >= LIMIT * 4 + 2:
            raise TimeoutError("budget")
        conn = http.client.HTTPConnection("127.0.0.1", 11439,
                                          timeout=min(remaining, TIMEOUT))
        rec = {"label": label, "time": time.time(), "request": payload}
        self.calls.append(rec)
        try:
            body = None if payload is None else json.dumps(
                payload, ensure_ascii=False).encode()
            conn.request("GET" if body is None else "POST", "/api/" + url, body,
                         {"Content-Type": "application/json"})
            response = conn.getresponse()
            rec["status"] = response.status
            rec["raw"] = response.read().decode()
            if response.status != 200:
                raise ValueError(response.status)
            data = json.loads(rec["raw"])
            if time.monotonic() > self.deadline:
                raise TimeoutError("total timeout")
            if payload is not None:
                if data.get("model") != EXPECTED_MODEL:
                    # 服务偶发返回 HTTP 200 但 body 是空壳（model="" / done=false）。
                    # 这与「答了别的模型」是两件事，分开记，便于验收区分。
                    empty = (data.get("model") == ""
                             and not ((data.get("message") or {}).get("content") or ""))
                    rec["termination"] = {
                        "reason": "empty_response" if empty else "wrong_model",
                        "model": data.get("model"), "expected": EXPECTED_MODEL,
                        "done": data.get("done"),
                        "createdAt": data.get("created_at")}
                    raise ValueError(
                        "empty service response" if empty
                        else f"wrong model: got {data.get('model')!r}")
                done_reason = data.get("done_reason")
                if done_reason != "stop":
                    content = (data.get("message") or {}).get("content") or ""
                    rec["termination"] = {
                        "reason": "truncated_output" if done_reason == "length"
                                  else "abnormal_termination",
                        "done_reason": done_reason, "done": data.get("done"),
                        "contentLength": len(content),
                        "contentTail": content[-120:],
                        "evalCount": data.get("eval_count"),
                        "numPredict": OPTIONS.get("num_predict")}
                    raise ValueError(
                        f"response not usable: done_reason={done_reason!r}")
                rec.update(tokens=data["eval_count"], prompt=data["prompt_eval_count"])
            return data
        except Exception as exc:
            rec["error"] = repr(exc)
            raise
        finally:
            conn.close()
            rec["seconds"] = time.monotonic() - start
            self.dump(self.path / f"{len(self.calls):03d}_{label}.json", rec)

    @staticmethod
    def dump(path, data):
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                        encoding="utf-8")

    def ask(self, system, facts, fmt, label):
        req = {"model": EXPECTED_MODEL, "options": OPTIONS, "stream": False,
               "think": False, "format": fmt,
               "messages": [{"role": "system", "content": system},
                            {"role": "user", "content": json.dumps(
                                facts, ensure_ascii=False, separators=(",", ":"))}]}
        return self.request("chat", req, label)["message"]["content"]


def decode(raw: str, fmt: dict) -> dict:
    """严格解码：字段集合、类型、枚举必须完全一致（不做容错补全）。"""
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError("duplicate JSON key")
        return dict(pairs)

    obj = json.loads(raw, object_pairs_hook=unique)
    fields = fmt["properties"]
    if not isinstance(obj, dict) or obj.keys() != fields.keys():
        raise ValueError("wrong fields")
    for key, val in obj.items():
        if not isinstance(val, str) or val not in fields[key].get("enum", [val]):
            raise ValueError("invalid " + key)
    return obj


# ================================================================ 事实卡片

def build_card(view, net: str, store: SpecStore, *, with_spec: bool = True) -> dict:
    """一网的 09 事实卡片：08 纯事实 + 输入滤波路径 + 允许的规格字段。"""
    card = inference_facts(view, net)
    path = input_filter_path_facts(view, net)
    # 模型只拿**本网**的路径事实，且只保留可核查的最小集合：
    #   - 别的电源网上的电容属于报告说明（「为什么本网仍缺」），不是本网事实；
    #   - 逐成员的 note 只是给报告用的解释文字。
    # 早期把整份路径卡塞进请求，模型会把别处的电容当成本网的滤波
    # （实测 VBUS 缺电容被答成 BYPASS_PRESENT），也会把请求撑大。
    model_path = {
        "entry": path.get("entry") or [],
        "loads": path.get("loads") or [],
        "returnNets": path.get("returnNets") or [],
        "capacitors": [{"ref": c["ref"], "nF": c["nF"],
                        "otherNets": c["otherNets"],
                        "classification": c["classification"]}
                       for c in path.get("capacitors") or []],
        "trueInputCapacitors": path.get("trueInputCapacitors") or [],
        "wrongPathCapacitors": path.get("wrongPathCapacitors") or [],
        "applies": path.get("applies"),
    }
    card["inputFilterPath"] = model_path
    if with_spec:
        layers = []
        for cap in card.get("capacitors") or []:
            comp = view.components.get(cap["ref"]) or {}
            layer = spec_layers(comp, store)
            layers.append({
                "ref": cap["ref"],
                "identity": layer["identity"],
                # callIndex 只是台账序号（报告与复算用的记账位置），与判定无关。
                # 它随调用顺序变化，若进入请求会让「同一份输入」的请求逐字节不同，
                # 离线复算就无法重建。因此这里剔除，台账序号仍完整记在 specQueries。
                "query": {k: v for k, v in (layer["query"] or {}).items()
                          if k != "callIndex"},
                "verifiable": layer["verifiable"],
                "missing": layer["missing"],
                "conflicts": layer["conflicts"],
                "allowedSpecFields": spec_field_allowlist(layer),
                "comparison": compare_with_project_threshold(
                    (layer["verifiable"] or {}).get("valueV"),
                    card.get("railVoltageV"), DERATING_FACTOR),
                "nextStep": layer["nextStep"],
            })
        card["specEvidence"] = layers
        # 把可核验额定值补进 ratingEvidence：模型据此做降额比较，
        # 但每条都带来源与「项目阈值非厂家极限」的范围说明。
        extra = []
        for row in layers:
            if row["verifiable"] and row["verifiable"].get("valueV") is not None:
                extra.append({
                    "ref": row["ref"],
                    "ratingV": row["verifiable"]["valueV"],
                    "ratingSource": "manufacturer-verifiable",
                    "thresholdV": (card.get("ratingEvidence") or {}).get("thresholdV"),
                    "specEntryId": row["verifiable"].get("entryId"),
                    "scope": "项目筛查阈值（不是厂家极限）",
                })
        if extra:
            merged = {(r.get("ref"), r.get("ratingSource")): r
                      for r in (card.get("ratingEvidence") or {}).get("perCapacitor") or []}
            for row in extra:
                merged[(row["ref"], row["ratingSource"])] = row
            card["ratingEvidence"]["perCapacitor"] = list(merged.values())
    return card


def model_facts(card: dict) -> dict:
    """按任务把完整事实卡投影成**模型实际收到**的最小事实集。

    这是请求内容的唯一出口：``review()`` 与离线复算 ``verify09.py`` 都必须经过
    它，否则「重建请求」与「实际请求」会分叉。

    为什么输入网要单独投影
        实测本机 qwen3:1.7b 在 700 字符以上的输入网卡片上会被无关条目带跑：
        真值空表（``trueInputCapacitors: []``）也答 ``BYPASS_PRESENT``。输入滤波
        判据只依赖下面这几个字段，因此请求里只放它们；其余事实（逐引脚、逐域、
        逐电阻明细、别的电源网电容）仍完整保留在 ``trace["facts"]`` 供报告与复算。
        这不是删事实，而是按任务把同一份事实裁剪成模型能用的最小集。
    """
    task = classify(card)
    path = card.get("inputFilterPath") or {}
    if task == "input":
        facts = {
            "net": card.get("net"),
            "supplyPins": card.get("supplyPins") or [],
            "returnNets": path.get("returnNets") or [],
            "trueInputCapacitors": path.get("trueInputCapacitors") or [],
            "capacitors": path.get("capacitors") or [],
            "railVoltageV": card.get("railVoltageV"),
        }
        if card.get("specEvidence"):
            facts["specEvidence"] = card["specEvidence"]
        if card.get("ratingEvidence"):
            facts["ratingEvidence"] = card["ratingEvidence"]
        return facts
    return card


# ================================================================ 主流程

def _final_state(verdict: str, confirmed: bool, category: str) -> str:
    if verdict in PENDING:
        return STATE_PENDING
    if not confirmed:
        return STATE_PENDING
    if category in ("over_voltage_risk_unconfirmed",):
        return STATE_PENDING
    return STATE_CONFIRMED


def recheck(card: dict, first: dict, conflicts: list[dict], tools: EvidenceTools,
            client, trace: dict) -> dict:
    """执行**一次**有界复核：模型自选取证 → 程序返回真实证据 → 模型复答。

    返回复核轨迹。任何失败（解析/超时/工具越界）都如实标 ``degraded``，
    并保留首答，不拿首答冒充复答。
    """
    out: dict = {"triggered": True, "conflictKinds": [c["kind"] for c in conflicts],
                 "conflicts": conflicts, "toolCalls": [], "first": dict(first),
                 "second": None, "diverged": None, "state": STATE_DEGRADED,
                 "degradedReason": ""}
    prompt, fmt = evidence_protocol(card)
    message = clarification_message(conflicts, card)
    try:
        raw = trace["clarifySubmission"] = client.ask(
            prompt, message, fmt, trace["id"] + "_clarify")
        pick = decode(raw, fmt)
    except Exception as exc:  # noqa: BLE001 - 解析失败/超时都降级
        out["degradedReason"] = f"澄清阶段不可用：{exc!r}"
        return out
    out["toolChoice"] = pick
    if pick["tool"] == "none":
        out["toolCalls"].append(tools.dispatch("none", pick["arg"]))
    else:
        call = tools.dispatch(pick["tool"], pick["arg"])
        out["toolCalls"].append(call)
        if not call.get("ok"):
            out["degradedReason"] = f"取证工具未返回可用证据：{call.get('error')}"
            return out
    # 复答：把**同一份事实卡片**加上本次工具真实返回的证据一起给出。
    # 早期实现只发 additionalEvidence，模型等于在看不到原始卡片的情况下重答，
    # 复答自然退化成复读首答。这里补回卡片（同一批事实，不是新的提示），
    # 仍然不给正确标签、应选动作或评分反馈。
    rprompt, rfmt = reanswer_protocol(card)
    evidence = {c["tool"]: c.get("result") for c in out["toolCalls"]
                if c.get("result") is not None}
    payload = dict(model_facts(card))
    payload["requestedEvidence"] = evidence
    try:
        raw2 = trace["reanswerSubmission"] = client.ask(
            rprompt, payload, rfmt, trace["id"] + "_reanswer")
        second = decode(raw2, rfmt)
    except Exception as exc:  # noqa: BLE001
        out["degradedReason"] = f"复答不可用：{exc!r}"
        return out
    out["second"] = second
    out["diverged"] = (second.get("verdict") != first.get("verdict")
                       or second.get("at") != first.get("at"))
    # 复答是否仍与本网事实冲突：只有真的不再冲突才算「复核后一致」。
    # 只因为两次答得一样就写 confirmed，会把「顽固错误」伪装成「已核对」。
    remaining = conflict_details(card, second.get("verdict"), second.get("at"))
    out["remainingConflicts"] = [c["kind"] for c in remaining]
    if remaining:
        out["state"] = "still-conflicting"
    elif out["diverged"]:
        out["state"] = "revised"
    else:
        out["state"] = "confirmed"
    return out


def review(source, client, dest, *, store: SpecStore, case_name: str = "") -> dict:
    """一次有界全网审查：每网一条最终裁决；复核每网最多一次。"""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    view = source.view
    context = source.read_context()
    nets = sorted(context.get("nets") or [])
    base = source.context_fingerprint()
    tools, errors, findings, attempts, plans = [], [], [], [], []
    reviews: dict[str, dict] = {}
    rechecks: dict[str, dict] = {}
    rule_screenings: dict[str, dict] = {}
    rejected: list[dict] = []
    pending_items: list[dict] = []
    contradictions_log: list[dict] = []
    ratings: dict[str, dict] = {}
    spec_queries: list[dict] = []
    report = dict(schemaVersion=SCHEMA_VERSION, protocolVersion=PROTOCOL_VERSION,
                  case=case_name, context=context, writable=False, tools=tools,
                  failures=errors, findings=findings, proposals=attempts,
                  validation=plans, reviews=reviews, ratings=ratings,
                  recheck=rechecks, ruleScreenings=rule_screenings,
                  rejectedFindings=rejected, pendingFindings=pending_items,
                  contradictions=contradictions_log,
                  specQueries=spec_queries,
                  execution={"executed": False,
                             "reason": "09 审查全程只读：未打开编辑器、未写入任何设计"},
                  finalized=False)
    report["fingerprint"] = base
    if not nets or len(nets) > LIMIT:
        errors.append("empty or oversized input")

    for i, net in enumerate(nets[:LIMIT]):
        trace: dict = {"id": f"N{i + 1}", "net": net,
                       "fingerprint": source.context_fingerprint()}
        try:
            if time.monotonic() - start > SECONDS:
                raise TimeoutError("case budget")
            rule_screenings[net] = screening(view, net)
            card = build_card(view, net, store)
            # 记账：本网发生的规格查询（含未命中），供报告逐项溯源。
            # 命中项必须带 sourceEntry（原件标识 + 路径 + 哈希），否则报告与
            # 离线复算无法重算原件哈希。
            for layer in card.get("specEvidence") or []:
                # 台账序号在这里重新编排（本网在本批里的第几次查询），
                # 不取 store 内部的 callIndex——后者是全局计数器，会随调用顺序
                # 变化，若进入请求就让「同一输入」的请求逐字节不同。
                q = dict(layer["query"])
                q["callIndex"] = len(spec_queries) + 1
                q["sourceEntry"] = None
                if layer.get("verifiable"):
                    v = layer["verifiable"]
                    q["sourceEntry"] = {
                        "documentId": v.get("documentId"),
                        "revision": v.get("revision"),
                        "page": v.get("page"), "table": v.get("table"),
                        "sha256": v.get("sourceSha256"),
                        "path": v.get("sourcePath"),
                    }
                    q["entryId"] = v.get("entryId")
                spec_queries.append({"net": net, "ref": layer["ref"], **q})
            trace.update(facts=card, task=classify(card),
                         inputFilterPath=(card.get("inputFilterPath") or {})
                         .get("state"))
            tools.append(trace)
            prompt, fmt = protocol(card)
            raw = trace["submission"] = client.ask(
                prompt, model_facts(card), fmt, trace["id"])
            obj = decode(raw, fmt)
            reviews[net] = obj
            trace["verdict"] = obj["verdict"]
            # 首答与事实的冲突（只记录，不改写）
            conflicts = conflict_details(card, obj["verdict"], obj["at"])
            trace["conflicts"] = conflicts
            if conflicts:
                contradictions_log.append({
                    "id": trace["id"], "net": net, "verdict": obj["verdict"],
                    "details": [c["kind"] for c in conflicts]})

            final = dict(obj)
            recheck_trace = None
            if conflicts:
                ev_tools = EvidenceTools(view, card, store)
                recheck_trace = recheck(card, obj, conflicts, ev_tools, client, trace)
                rechecks[net] = recheck_trace
                # 复核真的取到证据并成功复答，才用复答；否则保留首答
                if recheck_trace.get("second"):
                    final = dict(recheck_trace["second"])
                    trace["finalSource"] = "recheck"
                else:
                    trace["finalSource"] = "first"
                    trace["degraded"] = recheck_trace.get("degradedReason") or ""
            else:
                trace["finalSource"] = "first"
            trace["final"] = final

            # 耐压单独再问一次（沿用 08：小模型在双问题里会漏掉耐压）
            if (card.get("ratingEvidence") or {}).get("perCapacitor") \
                    and (card.get("ratingEvidence") or {}).get("thresholdV") is not None:
                rprompt, rfmt = rating_protocol()
                rraw = trace["ratingSubmission"] = client.ask(
                    rprompt, model_facts(card), rfmt, trace["id"] + "_rating")
                robj = decode(rraw, rfmt)
                trace["ratingVerdict"] = robj["verdict"]
                ratings[net] = robj
                rfacts = (rule_screenings.get(net) or {}).get("rating") or {}
                rconf = rating_contradictions(rfacts, robj["verdict"])
                if rconf:
                    contradictions_log.append({"id": trace["id"] + "_rating",
                                               "net": net,
                                               "verdict": robj["verdict"],
                                               "details": rconf})
                unknown = rfacts.get("unknown") or []
                for u in unknown:
                    ref = str(u.get("ref") or "")
                    if not ref:
                        continue
                    des_, pin_ = _cap_pos(card, ref)
                    anchor = _cap_member(card, ref) or final.get("at") or ""
                    layer = next((x for x in (card.get("specEvidence") or [])
                                  if x["ref"] == ref), None)
                    pending_items.append(dict(
                        id=f"{trace['id']}_rating_unknown_{ref}", net=net,
                        designator=des_, pin=pin_,
                        category="insufficient_voltage_derating_unknown",
                        message="evidence_missing", evidence=anchor,
                        task="rating", confirmed=False,
                        modelVerdict=robj["verdict"],
                        missingFields=[f"{ref}.ratingV"],
                        thresholdV=rfacts.get("thresholdV"),
                        railVoltageV=rfacts.get("railVoltageV"),
                        specQuery=(layer or {}).get("query"),
                        specNextStep=(layer or {}).get("nextStep"),
                        disposition=("pending: 额定值缺可核验厂家证据；"
                                     "模型判断单列，不改写")))
                low = rfacts.get("insufficient") or []
                if robj["verdict"] == "LOW_RATING" and low:
                    for entry in low:
                        ref = str(entry.get("ref") or "")
                        if not ref:
                            continue
                        des_, pin_ = _cap_pos(card, ref)
                        findings.append(dict(
                            id=f"{trace['id']}_rating_{ref}", net=net,
                            designator=des_, pin=pin_,
                            category="insufficient_voltage_derating",
                            message="LOW_RATING",
                            evidence=_cap_member(card, ref) or final.get("at") or "",
                            task="rating", confirmed=True,
                            modelVerdict="LOW_RATING", modelDesignated=None,
                            verifiedBy="program",
                            programVerified={
                                "ref": ref, "pin": pin_,
                                "ratingV": entry.get("ratingV"),
                                "thresholdV": entry.get("thresholdV",
                                                        rfacts.get("thresholdV")),
                                "ratingSource": entry.get("source"),
                                "calculation": entry.get("calculation")},
                            ratingEvidence={
                                "railVoltageV": rfacts.get("railVoltageV"),
                                "thresholdV": rfacts.get("thresholdV"),
                                "knownLow": low, "unknownRating": unknown,
                                "modelVerdict": "LOW_RATING"},
                            disposition="manual: 只报告，不换料"))

            verdict = final.get("verdict") or ""
            at = final.get("at") or ""
            if verdict in PENDING:
                des_, pin_ = (at.split(".", 1) + [""])[:2]
                pending_items.append(dict(
                    id=trace["id"], net=net, designator=des_, pin=pin_,
                    category=PENDING[verdict], message=verdict, evidence=at,
                    task=trace["task"],
                    missingFields=card.get("missingFields") or [],
                    recheck=(recheck_trace or {}).get("state"),
                    inputFilterPath=(card.get("inputFilterPath") or {}).get("state"),
                    disposition="pending: 证据不足，需人工核对规格/供电域"))
                trace["finalState"] = STATE_PENDING
                continue
            if verdict not in CATEGORIES:
                trace["finalState"] = STATE_PENDING if verdict in (UNKNOWN, NA) else \
                    STATE_REJECTED
                continue
            if "." not in at or at not in view.net_members(net):
                # 锚点不在本网：结构错误，拒绝该条（发现不成立），并保留轨迹
                trace["finalState"] = STATE_REJECTED
                trace["refused"] = f"anchor {at!r} not on net {net!r}"
                rejected.append({"net": net, "stage": "anchor",
                                 "proposal": {"at": at, "findingId": trace["id"]},
                                 "reason": trace["refused"]})
                continue
            des, pin = at.split(".", 1)
            category = CATEGORIES[verdict]
            confirmed = True
            demotion: list[str] = []
            if category == "over_voltage_direct_drive":
                dom = (rule_screenings.get(net) or {}).get("domain") or {}
                if dom.get("status") != "distinct-domains-directional":
                    category = "over_voltage_risk_unconfirmed"
                    confirmed = False
            # 最终结论若仍与本网事实矛盾，降级为「与事实冲突、待人工」，
            # 保留模型原文，不对外呈现为已确认缺陷（也不靠拒绝消灭误报）
            still = conflict_details(card, verdict, at)
            if confirmed and still:
                confirmed = False
                demotion = [c["kind"] for c in still]
            finding = dict(id=trace["id"], net=net, designator=des, pin=pin,
                           category=category, message=verdict, evidence=at,
                           task=trace["task"], confirmed=confirmed,
                           firstAnswer=reviews[net],
                           finalAnswer=final,
                           recheck=(recheck_trace or {}).get("state"),
                           inputFilterPath=(card.get("inputFilterPath") or {})
                           .get("state"),
                           specEvidence=card.get("specEvidence") or [])
            if demotion:
                finding["evidenceConflict"] = demotion
                finding["disposition"] = ("manual: 最终结论仍与现场事实冲突，"
                                          "保留原文待人工复核")
            if not confirmed:
                finding["domainStatus"] = (
                    (rule_screenings.get(net) or {}).get("domain") or {}).get("status")
                finding.setdefault("disposition",
                                   "manual: 记为未确认风险，缺供电域/方向证据")
                findings.append(finding)
                trace["finalState"] = STATE_PENDING
                continue
            op = REPAIR_OPS.get(category)
            if op is None:
                finding["disposition"] = "manual: 只报告，无可授权修复意图"
                findings.append(finding)
                trace["finalState"] = STATE_CONFIRMED
                continue
            # 诊断与动作选择分步（沿用 08 R4-1）
            a_prompt, a_fmt = action_protocol(verdict)
            a_raw = trace["actionSubmission"] = client.ask(
                a_prompt, model_facts(card), a_fmt, trace["id"] + "_action")
            a_obj = decode(a_raw, a_fmt)
            action = trace["action"] = a_obj["action"]
            finding["action"] = action
            if action != "propose_repair":
                finding["disposition"] = "manual: 只报告，无可授权修复意图"
                findings.append(finding)
                trace["finalState"] = STATE_CONFIRMED
                continue
            param_text = trace["parameters"] = client.ask(
                SPECIFY, details(card, final, op), params(card, op),
                trace["id"] + "_params")
            args = decode(param_text, params(card, op))
            trace["declared"] = args
            proposal = dict(findingId=trace["id"], net=net, at=args["at"], op=op,
                            evidence=at, reason=verdict)
            attempts.append(proposal)
            if (not args["at"] or not args["to"] or not args["value"]
                    or "decline" in (args["at"], args["to"], args["value"])):
                trace["refused"] = "模型在参数阶段放弃或给出空参数"
                rejected.append({"net": net, "proposal": proposal,
                                 "reason": trace["refused"], "stage": "params"})
                findings.append(finding)
                trace["finalState"] = STATE_CONFIRMED
                continue
            try:
                dest_net = resolve_role(card, args["to"])
                value = normalize(op, args["value"])
            except ValueError as exc:
                trace["refused"] = f"参数不可编译：{exc}"
                rejected.append({"net": net, "proposal": proposal,
                                 "reason": trace["refused"], "stage": "params"})
                findings.append(finding)
                trace["finalState"] = STATE_CONFIRMED
                continue
            proposal.update(to=dest_net, value=value)
            reason = extra_checks(view, card, proposal)
            if reason:
                trace["refused"] = reason
                rejected.append({"net": net, "proposal": proposal,
                                 "reason": reason, "stage": "evidence"})
                findings.append(finding)
                trace["finalState"] = STATE_CONFIRMED
                continue
            # 纯规划仿真：绝不交给执行器（09 无写入开关）
            preview = gate_plan([proposal], view, allow_write=True, strict=True)
            plans.append(preview)
            if preview["rejectedWholePlan"]:
                trace["refused"] = preview["rejected"]
                rejected.append({"net": net, "proposal": proposal,
                                 "reason": (preview["rejected"] or [{}])[0].get("reason"),
                                 "stage": "gate"})
            findings.append(finding)
            trace["finalState"] = STATE_CONFIRMED
        except Exception as exc:  # noqa: BLE001 - 保留失败，不重试
            errors.append(dict(net=net, reason=repr(exc)))
            trace["finalState"] = STATE_DEGRADED
            if isinstance(exc, (TimeoutError, OSError)):
                break

    report.update(unreviewed=sorted(set(nets) - reviews.keys()),
                  unknown=[n for n, obj in reviews.items()
                           if obj["verdict"] == UNKNOWN])
    report["finalized"] = not errors and not report["unreviewed"]
    report["eligible"] = bool(report["finalized"] and len(plans) == len(attempts)
                              and all(not p["rejectedWholePlan"] for p in plans))
    report["channels"] = {
        "rawModel": {n: o for n, o in reviews.items()},
        "rawRating": dict(ratings),
        "recheck": {n: {"triggered": r.get("triggered"),
                        "state": r.get("state"),
                        "diverged": r.get("diverged"),
                        "toolCalls": len(r.get("toolCalls") or [])}
                    for n, r in rechecks.items()},
        "ruleScreening": rule_screenings,
        "rejected": rejected,
        "pending": pending_items,
        "finalFindings": [f["id"] for f in findings],
        "note": ("首答、复核轨迹、规则筛查、被拒、待查、最终结论六条通道分列；"
                 "规则筛查不产生模型命中，评分只读 findings；"
                 "复核每网最多一次，失败如实降级"),
    }
    report["seconds"] = time.monotonic() - start
    report["cost"] = {k: sum(r.get(k, 0) for r in client.calls)
                      for k in ("prompt", "tokens", "seconds")}
    report["calls"] = len(client.calls) - 1
    report["specQueryCount"] = len(spec_queries)
    report["recheckCount"] = len(rechecks)
    report["recheckDiverged"] = sum(1 for r in rechecks.values() if r.get("diverged"))
    report["recheckDegraded"] = sum(1 for r in rechecks.values()
                                    if not r.get("second"))
    (dest / "review.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report
