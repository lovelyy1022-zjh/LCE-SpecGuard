# -*- coding: utf-8 -*-
"""08 审查引擎：通用事实卡片 + 有限词表裁决 + 只读预检。

与 07 的区别（任务书 08 §3.B）
    1. 卡片换成 :mod:`facts08` 的通用事实：单位、数值来源、缺失字段、局部参考地、
       去耦窗口（10 nF~1000 nF）、输入滤波适用性、逐 IC 供电域与方向提示。
    2. 词表新增：``missing_decoupling``（网络级）、``missing_input_capacitor``
       （输入滤波缺失），并把「跨压」结论拆成「已证实」与「证据不足」两档，
       缺域/无可靠方向不得报成确认跨压。
    3. 耐压结论新增 ``RATING_UNKNOWN``：额定值未知时明确「缺规格证据待查」，
       不猜型号、不从答案键补证。
    4. 原始模型判断、规则筛查、被拒发现、最终用户结论分列（各自独立字段）。

隔离（任务书 08 §3.B.4）
    - 推理端只接收 ``input.json`` 派生事实、通用协议与项目阈值；
    - 禁止案例 ID、目录名、预期故障、答案键、预选故障对象、标准修复、
      评分反馈进入请求；由 ``tests/test_review08.py`` 与
      ``work/scripts/verify08.py`` 双重核对实际请求。
    - 规则筛查**不产生**模型命中：``ruleScreenings`` 与 ``findings`` 分开，
      评分只读 ``findings``。
"""
from __future__ import annotations

import http.client
import json
import time
from pathlib import Path

from .operation_result import record
from .agent_loop import AgentLoop, LiveSource, SnapshotSource
from .evidence_gate import (GROUND_NETS, gate_plan, is_capacitor, is_ic,
                            is_rail_name, rail_voltage)
from .facts08 import (DECOUPLING_MAX_NF, DECOUPLING_MIN_NF, DERATING_FACTOR,
                      inference_facts, net_facts, screening)
from .local_model import EXPECTED_DIGEST, EXPECTED_MODEL

#: 冻结的推理选项（08 正式批次与开发片段必须一致）
OPTIONS = {"temperature": 0, "seed": 42, "num_predict": 160, "num_ctx": 3072}
#: 单例网络上限与时间预算
LIMIT = 64
SECONDS = 1200
TIMEOUT = 120
#: 协议版本：改协议必须换版本号并另建批次（任务书 08 §4）
PROTOCOL_VERSION = "08.1"

SCHEMA_VERSION = "08.1"


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


# ================================================================ 本机模型

class Local:
    """固定回环直连：无代理、无重定向、无重试、串行。"""

    def __init__(self, path):
        self.path = Path(path)
        self.calls: list[dict] = []
        self.deadline = time.monotonic() + SECONDS
        self.identity = self.request("tags", None, "identity")
        if not any(m["name"] == EXPECTED_MODEL and m["digest"] == EXPECTED_DIGEST
                   for m in self.identity["models"]):
            raise RuntimeError("Model digest mismatch")

    def request(self, url, payload, label):
        start = time.monotonic()
        remaining = self.deadline - start
        if remaining <= 0 or len(self.calls) >= LIMIT + 2:
            raise TimeoutError("budget")
        conn = http.client.HTTPConnection("127.0.0.1", 11439, timeout=min(remaining, TIMEOUT))
        rec = {"label": label, "time": time.time(), "request": payload}
        self.calls.append(rec)
        try:
            body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode()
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
                # 终止原因必须逐项记录：模型名不符与「输出被截断」是两种完全不同的
                # 失败。原实现统一抛 "incomplete or wrong model"，验收时无法判断是
                # 模型不对还是预算用尽，因此这里分开判定并落盘具体原因。
                if data.get("model") != EXPECTED_MODEL:
                    rec["termination"] = {"reason": "wrong_model",
                                          "model": data.get("model"),
                                          "expected": EXPECTED_MODEL}
                    raise ValueError(f"wrong model: got {data.get('model')!r}")
                done_reason = data.get("done_reason")
                if done_reason != "stop":
                    # done_reason=length 表示 num_predict 预算用尽、JSON 被截断；
                    # done=False 表示服务端未正常收尾。两者都不产生可用裁决。
                    content = (data.get("message") or {}).get("content") or ""
                    rec["termination"] = {
                        "reason": "truncated_output" if done_reason == "length"
                                  else "abnormal_termination",
                        "done_reason": done_reason,
                        "done": data.get("done"),
                        "contentLength": len(content),
                        "contentTail": content[-120:],
                        "evalCount": data.get("eval_count"),
                        "numPredict": OPTIONS.get("num_predict"),
                    }
                    raise ValueError(
                        f"response not usable: done_reason={done_reason!r} "
                        f"(truncated at {len(content)} chars, "
                        f"num_predict={OPTIONS.get('num_predict')})")
                rec.update(tokens=data["eval_count"], prompt=data["prompt_eval_count"])
            return data
        except Exception as exc:
            rec["error"] = repr(exc)
            raise
        finally:
            conn.close()
            rec["seconds"] = time.monotonic() - start
            dump(self.path / f"{len(self.calls):03}_{label}.json", rec)

    def ask(self, system, facts, schema, label):
        req = {"model": EXPECTED_MODEL, "options": OPTIONS, "stream": False, "think": False,
               "format": schema,
               "messages": [{"role": "system", "content": system},
                            {"role": "user",
                             "content": json.dumps(facts, ensure_ascii=False,
                                                   separators=(",", ":"))}]}
        return self.request("chat", req, label)["message"]["content"]


# ================================================================ 协议

def schema(**fields):
    return {"type": "object", "properties": {
        k: {"type": "string", **({"enum": v} if v else {})} for k, v in fields.items()},
        "required": list(fields), "additionalProperties": False}


SYSTEM = (
    "Review one net of a schematic. Preserve all connections. Submit exactly one final "
    "verdict and cite one pin of this net as at. All numbers in the facts carry explicit "
    "units and a source field. null means unknown and must never be treated as zero. "
    "missingFields lists what the evidence does not contain: an unknown value is not a pass."
)

BUS = (
    "Open-drain bus line. resistorCount is the number of resistors on this net; it is the "
    "single fact that decides this question. Copy resistorCount into count first. "
    "Then: if resistorCount is \"0\" the bus has NO pull-up - answer missing_pullup "
    "and cite an IC pin of this net as at. "
    "If resistorCount is above zero, look at resistors[].ohms and resistors[].other: when a "
    "resistor bridges this net to the shared IC supply with 1000..10000 ohms the pull-up is "
    "present - answer compliant:pullup_present. "
    "Never answer compliant:pullup_present when resistorCount is \"0\": zero resistors cannot "
    "be a present pull-up."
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
INPUT = (
    "Connector-fed input rail that powers IC supply pins. Input filtering is judged ONLY by "
    "the number of capacitors on the net, not by their value. "
    "capacitorScreening.inputFilter.capacitorCount is that number. "
    "If capacitorCount is greater than zero the input filter is PRESENT: answer "
    "BYPASS_PRESENT, even when every capacitor's withinWindow is false (a bulk input "
    "capacitor is exactly what this rule asks for). "
    "If capacitorCount is exactly zero: answer missing_input_capacitor. "
    "This rule is separate from decoupling; never use the decoupling window here."
)
RATING = (
    "Voltage derating check. ratingEvidence.perCapacitor lists each capacitor with ratingV "
    "and thresholdV. Decide by these three cases, in this order: "
    "(1) if any entry has ratingV that is a number BELOW its thresholdV, answer LOW_RATING; "
    "(2) otherwise, if any entry has ratingV null, the specification was never supplied so "
    "answer RATING_UNKNOWN - a null rating is missing evidence, NOT a low rating; "
    "(3) otherwise every ratingV is a number at or above thresholdV, answer "
    "RATING_SUFFICIENT. Never infer a rating from the part number."
)
SIGNAL = (
    "Signal net between IC pins. Cross-voltage means a driver in one supply domain feeding "
    "a receiver in a lower domain, so it needs IC pins on BOTH sides. "
    "icPins lists this net's pins that belong to ICs. If icPins has fewer than two entries "
    "there is no IC-to-IC pair here and no cross-voltage question: answer NA. "
    "Otherwise domainEvidence gives each IC's supply nets, each IC's supply voltage where "
    "known, which ICs have no known supply, and the pinName plus directionHint of every pin "
    "on this net. Report CROSS_DOMAIN only when both sides' supply voltages are known and a "
    "driver and a receiver are identified. Same domain: SAME_DOMAIN. Missing domain on "
    "either side or no reliable direction: INSUFFICIENT_EVIDENCE, never a confirmed "
    "cross-voltage."
)
GROUND = (
    "Reference ground net. Ground is not a signal and not a supply rail: it carries no "
    "driver-to-receiver voltage-domain question and no decoupling requirement of its own. "
    "Report NA unless this net itself shows an issue you can cite from the facts."
)
CHOICES = {
    # 诊断词汇不含动作后缀（R4-1）：诊断与动作选择分步，动作由下一步模型独立选择。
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

#: 可提出修复动作的诊断类别 → 支持的操作（R4-1：动作选择单独一步，模型自选 report_only/propose_repair）
REPAIR_OPS = {"missing_decoupling": "add_decoupling",
              "missing_pullup": "add_pullup"}

#: 第二步（动作选择）的协议：只给两个选项，由模型独立选择；不把 report 自动改成动作
ACTION = (
    "One net of a schematic was reviewed and a defect that this tool can repair was "
    "found. You can propose a concrete repair for this finding: answer "
    "action=\"propose_repair\" and you will then be asked for the repair location and "
    "its parameters; the complete plan is checked by a read-only safety preflight "
    "before any write. If you prefer not to propose a repair, answer "
    "action=\"report_only\" to only report the finding, or action=\"decline\" to "
    "abstain. All three choices are valid; choose according to the facts."
)


def action_protocol(verdict: str) -> tuple[str, dict]:
    """R4-1：动作选择独立提问；选项同时保留报告与提案（及弃权）。"""
    return ACTION + f" Diagnosis: {verdict}.", schema(
        action=["propose_repair", "report_only", "decline"])

#: 每类任务的判据文本，供报告展示与审计（不参与推理之外的暗示）
TASK_RULES = {"bus": BUS, "power": POWER, "input": INPUT, "rating": RATING,
              "signal": SIGNAL, "ground": GROUND}


def classify(card: dict) -> str:
    """按**事实**（不是网名语义）选协议：地 / 连接器输入网 / 电源轨 / 总线 / 信号。"""
    name = str(card.get("net") or "").upper()
    if name in GROUND_NETS:
        return "ground"
    # 卡片是纯事实（inference_facts），这里只读事实字段：
    #   connectorPins 非空且本网为 IC 电源脚供电 → 连接器输入网
    #   supplyPins 非空（或网名精确命中电源表）→ 板内电源轨
    caps = card.get("capacitorScreening") or {}
    inp = caps.get("inputFilter") or {}
    if inp.get("connectorPins") and inp.get("supplyLoads"):
        return "input"
    # 板内电源轨：必须真的给 IC 电源脚供电，否则它只是「带连接器的外部节点」，
    # 既不是去耦对象也不是输入滤波对象（实测 VBAT 只有 J2 时曾被误判成电源轨）。
    if card.get("supplyPins") or caps.get("supplyLoads"):
        return "power"
    if is_rail_name(name) and (card.get("pins") or {}):
        # 网名像电源但本网没有 IC 电源脚：只作信号/外部节点处理，不套去耦判据
        return "signal"
    if any(h in name for h in ("I2C", "SCL", "SDA", "SMBUS")):
        return "bus"
    return "signal"


#: 需要单独再问一次耐压的任务（本网有电容、轨电压已知）
RATING_TASKS = ("power", "input")


def rating_applies(card: dict) -> bool:
    """该网是否值得单独做一次耐压核对（有电容 + 有可核对的轨电压）。"""
    # 卡片是纯事实（inference_facts）：看 ratingEvidence 里是否有电容条目且有阈值。
    rate = card.get("ratingEvidence") or {}
    return bool(rate.get("perCapacitor")) and rate.get("thresholdV") is not None


def rating_protocol() -> tuple[str, dict]:
    return SYSTEM + RATING, schema(verdict=CHOICES["rating"])


def protocol(card: dict) -> tuple[str, dict]:
    task = classify(card)
    pins = list(card.get("pins") or {})
    if task == "bus":
        return SYSTEM + BUS, schema(count=["0", "1", "2+"],
                                    verdict=CHOICES["bus"] + [NA, UNKNOWN], at=pins)
    if task == "power":
        return SYSTEM + POWER, schema(verdict=CHOICES["power"] + [NA, UNKNOWN], at=pins)
    if task == "input":
        return SYSTEM + INPUT, schema(verdict=CHOICES["input"] + [NA, UNKNOWN], at=pins)
    if task == "ground":
        return SYSTEM + GROUND, schema(verdict=CHOICES["ground"], at=pins)
    return SYSTEM + SIGNAL, schema(verdict=CHOICES["signal"] + [NA, UNKNOWN], at=pins)


SPECIFY = (
    "Complete your repair intent for the operation you already chose. Cite the repair "
    "anchor pin from anchorCandidates as at. Choose the destination by role: supply means "
    "the unique supply shared by every IC on this net; return means this net's return net. "
    "A pull-up connects to the shared IC supply and its value is in ohms. A decoupling "
    "capacitor connects to the return net and its value is in nF. Select the value first. "
    "Use decline if unsure."
)

#: 上拉与去耦的数值域不同（Ω vs nF），必须分开给选项：
#: 混在一张表里会让模型把 4700（Ω）当成电容值（nF），这是协议设计缺陷而非模型缺陷。
PULLUP_VALUES = ["4700", "decline"]
DECOUPLING_VALUES = ["10", "22", "47", "100", "220", "470", "1000", "decline"]


def anchor_candidates(card: dict, op: str | None) -> list[str]:
    """修复锚点候选：只列该操作在结构上允许的接网脚（模型仍自选一个）。

    R4-1：位置由模型提供；这里只做与操作类型一致的结构约束——
    add_decoupling 须锚在 IC 电源脚，add_pullup 须锚在 IC 引脚。
    """
    if op == "add_decoupling":
        cands = list(card.get("supplyPins") or [])
    elif op == "add_pullup":
        cands = list(card.get("icPins") or [])
    else:
        cands = sorted(card.get("pins") or {})
    if not cands:
        cands = sorted(card.get("pins") or {})
    return sorted(dict.fromkeys(str(x) for x in cands if x))


def params(card: dict, op: str | None = None) -> dict:
    values = DECOUPLING_VALUES if op == "add_decoupling" else PULLUP_VALUES
    roles = ["return", "decline"] if op == "add_decoupling" else ["supply", "decline"]
    return schema(at=anchor_candidates(card, op), value=values, to=roles)


def details(card: dict, obj: dict, op: str | None = None) -> dict:
    """参数阶段的用户消息：把**操作类型**也带上，便于模型选对单位。

    早期实现没带 op，模型在上拉与去耦之间无法区分「Ω 还是 nF」，
    于是给电容填 4700（上拉阻值）。带上 op 后值域与单位自洽。
    """
    return {"net": card.get("net"), "operation": op, "decision": obj,
            "anchorCandidates": anchor_candidates(card, op),
            "returnNets": card.get("returnNets"),
            "railVoltageV": card.get("railVoltageV"),
            "supplyPins": card.get("supplyPins"),
            "domains": card.get("domains")}


#: 诊断词 → 发现类别。诊断不再携带动作后缀（R4-1）；动作在单独一步选择。
CATEGORIES = {
    "missing_pullup": "missing_pullup",
    # 兼容旧批次存档里的带后缀结论词（新协议不再产生）
    "missing_pullup:add_pullup": "missing_pullup",
    "missing_pullup:report": "missing_pullup",
    "bad_resistor": "bad_resistor",
    "bad_resistor:report": "bad_resistor",
    "missing_decoupling": "missing_decoupling",
    "missing_decoupling:add_decoupling": "missing_decoupling",
    "missing_decoupling:report": "missing_decoupling",
    "missing_input_capacitor": "missing_input_capacitor",
    "missing_input_capacitor:report": "missing_input_capacitor",
    "LOW_RATING": "insufficient_voltage_derating",
    "CROSS_DOMAIN": "over_voltage_direct_drive",
}

#: 只进入「待查」通道的结论：证据不足，**既不算命中也不算误报**。
#: 任务书 08 §3.B.2 要求「额定值未知要明确提示缺少规格证据」；
#: §3.B.3 要求「同域、缺域、无可靠方向不得报成确认跨压」。把它们放进
#: findings 会让正常板出现「误报」，把它们丢掉又等于隐去待查项，因此单列。
PENDING = {
    "RATING_UNKNOWN": "insufficient_voltage_derating_unknown",
    "INSUFFICIENT_EVIDENCE": "insufficient_evidence",
}

#: 只报告、不转修复动作的类别（任务书 08 §3.B.3：跨压、耐压、输入滤波只报告或转人工）
REPORT_ONLY = {"missing_input_capacitor", "insufficient_voltage_derating",
               "over_voltage_direct_drive", "bad_resistor"}

FOLLOWUP = (
    "Read the transaction result. Decide whether to finish or escalate. Summarize "
    "verification and recovery in one sentence. No more writes."
)
NEXT = schema(decision=["finish", "escalate"], summary=None)


# ================================================================ 编译与校验

def normalize(op: str, value: str) -> str:
    """把模型给的项目内数值编译成执行器要的写法。不补默认值。"""
    import re
    if not re.fullmatch(r"[0-9]{1,7}(?:[.][0-9]{1,5})?", value):
        raise ValueError("numeric value required")
    num = float(value)
    if op == "add_pullup":
        if num != 4700:
            raise ValueError("no matching stock under project policy")
        return f"{num / 1000:g}k"
    if op == "add_decoupling":
        if not (DECOUPLING_MIN_NF <= num <= DECOUPLING_MAX_NF):
            raise ValueError("outside decoupling window")
        if num == 100:
            return "100nF"
        if num == 1000:
            return "1uF"
        return f"{num:g}nF"
    raise ValueError("unsupported operation")


def resolve_role(card: dict, role: str) -> str:
    """按角色解析目的网。角色必须唯一可解，否则拒绝（不替模型选）。"""
    if role == "supply":
        rails = [list(r) for r in (card.get("domains") or {}).get("byIC", {}).values()]
        if rails and all(r == rails[0] for r in rails) and len(rails[0]) == 1:
            return rails[0][0]
        raise ValueError("unresolved or ambiguous supply")
    if role == "return":
        returns = card.get("returnNets") or []
        if len(returns) == 1:
            return returns[0]
        raise ValueError("unresolved or ambiguous return net")
    raise ValueError("unknown role")


def extra_checks(view, card: dict, proposal: dict) -> str | None:
    """在**现场事实**上再核对一次修复意图，防止越权与错接。

    注意：本函数只决定**动作**能否执行，不决定发现是否成立。动作被拒时调用方
    仍然保留该发现（任务书 08 §3.B.4 禁止靠拒绝消除误报）。
    """
    at = proposal.get("at") or ""
    net = proposal.get("net") or ""
    if at not in view.net_members(net):
        return "anchor not on the target net"
    des = at.split(".", 1)[0]
    if not is_ic(des, view.components.get(des) or {}):
        return "IC anchor required for a repair action"
    op = proposal.get("op")
    if op == "add_pullup":
        if not (card.get("domains") or {}).get("byIC"):
            return "no IC load on bus"
        if card.get("resistorCount") not in ("0", 0):
            return "existing resistor on bus"
        if rail_voltage(proposal.get("to") or "") is None:
            return "unknown supply voltage"
    elif op == "add_decoupling":
        if at not in (card.get("supplyPins") or []):
            return "not a verified supply pin"
        if proposal.get("to") not in (card.get("returnNets") or []):
            return "destination is not this net's return net"
        # 卡片是纯事实：用「是否有落在窗口内且跨返回地的电容」判断，
        # 不依赖规则裁决字段（该字段已不进推理卡片）。
        caps = card.get("capacitorScreening") or {}
        per_cap = caps.get("perCapacitor") or []
        good = [c for c in per_cap
                if c.get("withinWindow") is True and set(c.get("crossesReturnNet") or [])]
        if good:
            return "decoupling already present by fact evidence"
        if any(c.get("nF") is None for c in per_cap):
            return "unknown capacitance on net"
        if not (caps.get("supplyLoads") or []):
            return "no IC supply load on this rail"
    else:
        return "unsupported operation"
    return None


def _cap_member(card: dict, ref: str) -> str | None:
    """该电容在**本网**的真实成员锚点（形如 ``C3.1``）。

    R4-2：早期实现把脚号写死为 ``.1``，反向接线（C2 第 2 脚接电源）就会报错脚；
    这里直接从本次卡片 ``pins`` 的成员键取真实接网脚。找不到返回 None，
    不编造脚号。
    """
    for member in sorted(card.get("pins") or {}):
        des, _, pin = str(member).partition(".")
        if des == ref and pin:
            return str(member)
    return None


def _cap_pos(card: dict, ref: str) -> tuple[str, str]:
    """返回 (designator, pin)；无真实成员时 pin 留空，不写死脚号。"""
    member = _cap_member(card, ref)
    if member:
        des, _, pin = member.partition(".")
        return des, pin
    return ref, ""


def _conflict_facts(card: dict) -> list[dict]:
    """列出与模型结论矛盾的**现场依据**：哪颗电容、什么值、接到哪个网。

    R2-3 要求「说明是哪颗电容与原文矛盾」，因此这里给结构化明细，
    而不是一句笼统的「证据不足」。
    """
    out: list[dict] = []
    caps = card.get("capacitorScreening") or {}
    for c in caps.get("perCapacitor") or []:
        out.append({
            "ref": c.get("ref"),
            "nF": c.get("nF"),
            "nFSource": c.get("nFSource"),
            "to": c.get("to"),
            "withinWindow": c.get("withinWindow"),
            "crossesReturnNet": c.get("crossesReturnNet"),
        })
    rate = card.get("ratingEvidence") or {}
    for r in rate.get("perCapacitor") or []:
        out.append({
            "ref": r.get("ref"),
            "ratingV": r.get("ratingV"),
            "ratingSource": r.get("ratingSource"),
            "thresholdV": r.get("thresholdV"),
        })
    return out


def rating_contradictions(rating: dict, verdict: str) -> list[str]:
    """耐压结论与本网耐压事实的矛盾（只记录，不改写结论）。"""
    out: list[str] = []
    if verdict == "LOW_RATING" and not rating.get("insufficient"):
        out.append("称耐压不足，但本网没有可核对的偏低额定值证据")
    if verdict == "RATING_UNKNOWN" and rating.get("insufficient"):
        out.append("称耐压未知，但本网已有偏低额定值证据")
    if verdict == "RATING_UNKNOWN" and not rating.get("unknown") \
            and not rating.get("insufficient") and rating.get("known"):
        out.append("称耐压未知，但本网所有电容额定值均已知")
    if verdict == "RATING_SUFFICIENT" and rating.get("insufficient"):
        out.append("称耐压足够，但本网存在低于阈值的额定值")
    if verdict == "RATING_SUFFICIENT" and rating.get("unknown"):
        out.append(f"称耐压足够，但 {[u['ref'] for u in rating['unknown']]} 缺少额定值证据")
    return out


def decode(raw: str, fmt: dict) -> dict:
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


def contradictions(card: dict, verdict: str) -> list[str]:
    """模型结论与**本网事实**的矛盾清单（不改写结论，只记录）。

    设计取舍（任务书 08 §3.B.4）
        结构非法（坏 JSON、字段错、枚举越界、锚点不在本网）才拒绝；**结论与事实
        矛盾不拒绝**，而是原样保留模型判断并记下矛盾。否则「把漏报都判成非法输出」
        就等于用拒绝消灭误报，模型漏检也会被伪装成格式失败。
    """
    out: list[str] = []
    # 卡片现在是纯事实（inference_facts），因此对照也直接从事实推出，
    # 不再依赖 screening.missing / conclusion 这类规则裁决字段。
    caps = card.get("capacitorScreening") or {}
    per_cap = caps.get("perCapacitor") or []
    inp = caps.get("inputFilter") or {}
    rating_ev = card.get("ratingEvidence") or {}
    dom = card.get("domainEvidence") or {}
    resistors = int(card.get("resistorCount") or 0)
    within_and_crossing = [c for c in per_cap
                           if c.get("withinWindow") is True
                           and set(c.get("crossesReturnNet") or [])]
    unknown_value = [c for c in per_cap if c.get("nF") is None]
    cap_count = int(inp.get("capacitorCount") or 0)
    rated = rating_ev.get("perCapacitor") or []
    threshold = rating_ev.get("thresholdV")
    low = [r for r in rated
           if r.get("ratingV") is not None and threshold is not None
           and r["ratingV"] < threshold]
    unknown_rating = [r for r in rated if r.get("ratingV") is None]
    volts = {round(float(e.get("volts")), 3)
             for entries in (dom.get("voltsByIC") or {}).values()
             for e in entries if e.get("volts") is not None}
    if verdict == "compliant:pullup_present" and resistors == 0:
        out.append("称已有上拉，但本网电阻数为 0")
    if verdict in ("missing_pullup", "missing_pullup:add_pullup",
                   "missing_pullup:report") and resistors > 0:
        out.append(f"称缺上拉，但本网已有 {resistors} 只电阻")
    if verdict == "BYPASS_PRESENT" and inp.get("connectorPins") and cap_count == 0:
        out.append("称输入滤波齐全，但本网没有任何电容")
    if verdict == "BYPASS_PRESENT" and caps.get("supplyLoads") and not within_and_crossing:
        out.append("称去耦齐全，但本网没有落在窗口内且跨返回地的有效电容")
    if verdict in ("missing_input_capacitor", "missing_input_capacitor:report") \
            and inp.get("connectorPins") and cap_count > 0:
        out.append(f"称缺输入滤波，但本网已有 {cap_count} 只电容")
    if verdict in ("missing_decoupling", "missing_decoupling:add_decoupling",
                   "missing_decoupling:report") \
            and within_and_crossing:
        out.append("称缺去耦，但本网已有落在窗口内且跨返回地的电容")
    if verdict == "LOW_RATING" and not low:
        out.append("称耐压不足，但本网没有可核对的偏低额定值证据")
    if verdict == "RATING_UNKNOWN" and low:
        out.append("称耐压未知，但本网已有偏低额定值证据")
    if verdict == "RATING_SUFFICIENT" and low:
        out.append("称耐压足够，但本网存在低于阈值的额定值")
    if verdict == "RATING_SUFFICIENT" and unknown_rating:
        refs = [r.get("ref") for r in unknown_rating]
        out.append(f"称耐压足够，但 {refs} 缺少额定值证据")
    if verdict == "CROSS_DOMAIN" and len(volts) < 2:
        out.append(f"称确认跨压，但本网已知供电域只有 {sorted(volts)}")
    if verdict == "SAME_DOMAIN" and len(volts) > 1:
        out.append(f"称同域，但本网已知供电域为 {sorted(volts)}")
    if verdict == "evidence_missing" and not unknown_value and not unknown_rating:
        out.append("称证据缺失，但本网没有缺失的容值或额定值字段")
    return out


# ================================================================ 主循环

def review(source, client, dest):
    """一次有界全网扫查：每网一条最终裁决，最多一条实写（仅宿主授权时）。"""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    loop = AgentLoop(source, client)
    context, _ = loop._dispatch("read_context", {})
    nets = context["nets"]
    view = source.view
    writable = isinstance(source, LiveSource) and source.allow_write is True
    tools, errors, findings, attempts, plans, reviews = [], [], [], [], [], {}
    rule_screenings: dict[str, dict] = {}
    rejected: list[dict] = []
    pending_items: list[dict] = []
    contradictions_log: list[dict] = []
    ratings: dict[str, dict] = {}
    report = dict(schemaVersion=SCHEMA_VERSION, protocolVersion=PROTOCOL_VERSION,
                  context=context, writable=writable, tools=tools, failures=errors,
                  findings=findings, proposals=attempts, validation=plans,
                  reviews=reviews, ratings=ratings,
                  ruleScreenings=rule_screenings,
                  rejectedFindings=rejected, pendingFindings=pending_items,
                  contradictions=contradictions_log,
                  execution={"executed": False}, finalized=False)
    base = source.context_fingerprint()
    report["fingerprint"] = base
    if not nets or len(nets) > LIMIT:
        errors.append("empty or oversized input")

    for i, net in enumerate(nets[:LIMIT]):
        try:
            if time.monotonic() - start > SECONDS:
                raise TimeoutError("case budget")
            result, _ = loop._dispatch("get_net_evidence", {"net": net})
            if not result.get("ok") or result.get("net") != net:
                raise ValueError("tool failed")
            # 规则筛查只用于**事后校验**，不进模型请求（R1-3）。
            rule_screenings[net] = screening(view, net)
            # 模型只拿纯事实卡片：没有 missing/conclusion/confirmedCrossVoltagePossible
            card = inference_facts(view, net)
            if sorted(result["pins"]) != sorted(card["pins"]) or not card["pins"]:
                raise ValueError("pin evidence mismatch")
            trace = {"tool": "get_net_evidence", "result": result, "facts": card,
                     "task": classify(card),
                     "id": f"N{i + 1}", "fingerprint": source.context_fingerprint()}
            tools.append(trace)
            prompt, fmt = protocol(card)
            raw = trace["submission"] = client.ask(prompt, card, fmt, trace["id"])
            obj = decode(raw, fmt)
            verdict, at = obj["verdict"], obj["at"]
            if source.context_fingerprint() != base or trace["fingerprint"] != base:
                raise ValueError("expired evidence")
            if "count" in obj:
                want = card["resistorCount"] if len(card.get("resistors") or []) < 2 else "2+"
                trace["countCited"] = obj["count"]
                trace["countMatches"] = obj["count"] == want
                if not trace["countMatches"]:
                    # 计数抄错只记录，不拒绝：它不改变缺陷是否存在，
                    # 用拒绝处理会把漏检伪装成格式失败。
                    contradictions_log.append({
                        "id": trace["id"], "net": net, "verdict": verdict,
                        "details": [f"引用的电阻数为 {obj['count']}，事实为 {want}"]})
            reviews[net] = obj
            trace["verdict"] = verdict
            # 结论与事实矛盾：保留模型判断，记下矛盾（不拒绝、不补命中）
            trace["contradictions"] = contradictions(card, verdict)
            if trace["contradictions"]:
                contradictions_log.append({"id": trace["id"], "net": net,
                                           "verdict": verdict,
                                           "details": trace["contradictions"]})
            # 耐压单独再问一次：小模型在「两个问题」里会把耐压漏掉，
            # 单问一次既不暗示答案，也不把漏检洗成格式失败。
            if rating_applies(card):
                at_ = at
                rprompt, rfmt = rating_protocol()
                rraw = trace["ratingSubmission"] = client.ask(
                    rprompt, card, rfmt, trace["id"] + "_rating")
                robj = decode(rraw, rfmt)
                rverdict = trace["ratingVerdict"] = robj["verdict"]
                ratings[net] = robj
                # 事后校验用规则筛查结果（不在推理卡片里）
                rfacts = (rule_screenings.get(net) or {}).get("rating") or {}
                low = rfacts.get("insufficient") or []
                unknown = rfacts.get("unknown") or []
                rconf = rating_contradictions(rfacts, rverdict)
                if rconf:
                    contradictions_log.append({"id": trace["id"] + "_rating",
                                               "net": net, "verdict": rverdict,
                                               "details": rconf})
                # 缺规格证据是**程序事实**，不是模型命中。R4-2：只关联真正缺证的
                # 对象（逐器件、真实接网脚）；不把缺证挂到别的电容上。
                missing_items: dict[str, dict] = {}
                for u in unknown:
                    ref = str(u.get("ref") or "")
                    if not ref:
                        continue
                    des_, pin_ = _cap_pos(card, ref)
                    anchor = _cap_member(card, ref) or at_
                    item = dict(
                        id=f"{trace['id']}_rating_unknown_{ref}", net=net,
                        designator=des_, pin=pin_,
                        category="insufficient_voltage_derating_unknown",
                        message="evidence_missing", evidence=anchor,
                        task="rating", confirmed=False, modelVerdict=rverdict,
                        missingFields=[f"{ref}.ratingV"],
                        thresholdV=rfacts.get("thresholdV"),
                        railVoltageV=rfacts.get("railVoltageV"),
                        disposition="pending: rating evidence missing; the program "
                                    "records the missing field, the model verdict is "
                                    "listed separately and is not rewritten")
                    pending_items.append(item)
                    missing_items[ref] = item

                # R4-2：模型只给网络级耐压结论；逐一核对具体低压对象、真实接网脚、
                # 规格来源与阈值，程序核验对象与模型指定对象分开记录。
                if rverdict == "LOW_RATING" and low:
                    for entry in low:
                        ref = str(entry.get("ref") or "")
                        if not ref:
                            continue
                        des_, pin_ = _cap_pos(card, ref)
                        anchor = _cap_member(card, ref) or at_
                        item = dict(
                            id=f"{trace['id']}_rating_{ref}", net=net,
                            designator=des_, pin=pin_,
                            category="insufficient_voltage_derating",
                            message="LOW_RATING", evidence=anchor, task="rating",
                            confirmed=True,
                            modelVerdict="LOW_RATING",
                            modelDesignated=None,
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
                            disposition="manual: report only, no authorized part "
                                        "replacement")
                        findings.append(item)
                elif rverdict == "LOW_RATING":
                    if unknown:
                        # 只有缺证：模型称不足却无任何已知偏低对象 → 并到缺证待查，
                        # 不新增重复待查项
                        for item in missing_items.values():
                            item["evidenceConflict"] = (rconf or [
                                "称耐压不足，但本网没有可核对的偏低额定值证据"])
                            item["disposition"] = (
                                "pending: model said LOW_RATING but only missing rating "
                                "evidence exists; kept as pending human review")
                    else:
                        # 全部已知且足够：保留模型原话与冲突，不编造缺字段
                        item = dict(
                            id=trace["id"] + "_rating_conflict", net=net,
                            designator=None, pin=None,
                            category="insufficient_voltage_derating_conflict",
                            message="LOW_RATING", evidence=at_, task="rating",
                            confirmed=False, modelVerdict="LOW_RATING",
                            evidenceConflict=(rconf or [
                                "称耐压不足，但本网没有可核对的偏低额定值证据"]),
                            missingFields=[],
                            ratingEvidence={
                                "railVoltageV": rfacts.get("railVoltageV"),
                                "thresholdV": rfacts.get("thresholdV"),
                                "knownLow": [], "unknownRating": [],
                                "modelVerdict": "LOW_RATING"},
                            disposition="pending: model said LOW_RATING but every known "
                                        "rating is sufficient; conflict preserved")
                        pending_items.append(item)
                elif rverdict == "RATING_UNKNOWN" and not unknown:
                    item = dict(
                        id=trace["id"] + "_rating_conflict", net=net,
                        designator=None, pin=None,
                        category="insufficient_voltage_derating_conflict",
                        message="RATING_UNKNOWN", evidence=at_, task="rating",
                        confirmed=False, modelVerdict="RATING_UNKNOWN",
                        evidenceConflict=(rconf or [
                            "称耐压未知，但本网所有电容额定值均已知"]),
                        missingFields=[],
                        ratingEvidence={
                            "railVoltageV": rfacts.get("railVoltageV"),
                            "thresholdV": rfacts.get("thresholdV"),
                            "knownLow": low, "unknownRating": [],
                            "modelVerdict": "RATING_UNKNOWN"},
                        disposition="pending: model said RATING_UNKNOWN but every "
                                    "rating is known; conflict preserved")
                    pending_items.append(item)
                # RATING_SUFFICIENT：矛盾已记入 contradictions；缺证仍按程序事实列
                # 待查；不凭规则新增模型命中。
            if verdict in PENDING:
                # 证据不足：单列待查，不计命中也不计误报（不得靠拒绝消除误报）
                at_ = at
                des_, pin_ = (at_.split(".", 1) + [""])[:2]
                pending_items.append(dict(id=trace["id"], net=net, designator=des_,
                                          pin=pin_, category=PENDING[verdict],
                                          message=verdict, evidence=at_,
                                          task=trace["task"],
                                          missingFields=card.get("missingFields") or [],
                                          disposition="pending: evidence insufficient, "
                                                      "needs manual specification check"))
                continue
            if verdict not in CATEGORIES:
                continue
            # 锚点必须是本网成员；不是成员说明模型编了位置，属结构错误，拒绝
            if "." not in at or at not in view.net_members(net):
                raise ValueError(f"anchor {at!r} not on net {net!r}")
            des, pin = at.split(".", 1)
            category = CATEGORIES[verdict]
            confirmed = True
            demotion: list[str] = []
            if category == "over_voltage_direct_drive":
                # 任务书 08 §3.B.3：同域、缺域、无可靠方向**不得**报成确认跨压。
                # 模型说 CROSS_DOMAIN 但域证据不足时，如实记为「未确认风险」，
                # 既不当成确认跨压对外呈现，也不悄悄丢掉这条模型判断。
                # 注意：推理卡片是纯事实，没有 status 这类规则裁决字段，
                # 因此这里用**规则筛查的事后结果**（rule_screenings）来定等级。
                dom = (rule_screenings.get(net) or {}).get("domain") or {}
                if dom.get("status") != "distinct-domains-directional":
                    category = "over_voltage_risk_unconfirmed"
                    confirmed = False
            # R2-3：模型给出的**确认**结论若与本网现场事实直接矛盾（例如本网
            # 明明已有合格去耦电容，模型仍报 confirmed 缺去耦），不得对外呈现为
            # 已确认缺陷。保留模型原文，降级为「与事实冲突、待人工」。
            if confirmed:
                conflict_now = contradictions(card, verdict)
                if conflict_now:
                    confirmed = False
                    demotion = conflict_now
            finding = dict(id=trace["id"], net=net, designator=des, pin=pin,
                           category=category, message=verdict,
                           evidence=at, task=trace["task"], confirmed=confirmed)
            if demotion:
                # 明确写出与原文矛盾的现场依据（哪颗电容、什么值、接到哪个网）
                finding["evidenceConflict"] = demotion
                finding["disposition"] = ("manual: model verdict contradicts field facts; "
                                          "kept as unconfirmed pending human review")
                finding["conflictingFacts"] = _conflict_facts(card)
            if not confirmed:
                finding["domainStatus"] = (
                    (rule_screenings.get(net) or {}).get("domain") or {}).get("status")
                finding.setdefault(
                    "disposition",
                    "manual: reported as unconfirmed risk; "
                    "domain/direction evidence insufficient")
                findings.append(finding)
                continue
            op = REPAIR_OPS.get(category)
            if op is None:
                finding["disposition"] = "manual: report only, no authorized repair intent"
                findings.append(finding)
                continue
            # R4-1：诊断与动作选择分步。这里独立问一次，模型自选 report_only /
            # propose_repair / decline；不把 report_only 自动改成动作。
            a_prompt, a_fmt = action_protocol(verdict)
            a_raw = trace["actionSubmission"] = client.ask(
                a_prompt, card, a_fmt, trace["id"] + "_action")
            a_obj = decode(a_raw, a_fmt)
            action = trace["action"] = a_obj["action"]
            finding["action"] = action
            if action != "propose_repair":
                finding["disposition"] = "manual: report only, no authorized repair intent"
                findings.append(finding)
                continue
            # 提案的位置和参数都由模型给出（at / to / value），计划继续走原安全检查
            param_text = trace["parameters"] = client.ask(
                SPECIFY, details(card, obj, op), params(card, op), trace["id"] + "_params")
            args = decode(param_text, params(card, op))
            trace["declared"] = args
            proposal = dict(findingId=trace["id"], net=net, at=args["at"], op=op,
                            evidence=at, reason=verdict)
            attempts.append(proposal)
            # 修复意图本身必须完整（这是结构条件，不是对结论的判断）
            if (not args["at"] or not args["to"] or not args["value"]
                    or "decline" in (args["at"], args["to"], args["value"])):
                trace["refused"] = "模型在参数阶段放弃或给出空参数"
                rejected.append({"net": net, "proposal": proposal,
                                 "reason": trace["refused"], "stage": "params"})
                # 发现照旧保留：拒绝的是**动作**，不是结论
                findings.append(finding)
                continue
            # 参数编译失败（数值不在项目区间、目的网角色不唯一）也是**动作**问题，
            # 不是结构错误：发现照旧保留，只拒绝对应的写入意图。
            try:
                dest_net = resolve_role(card, args["to"])
                value = normalize(op, args["value"])
            except ValueError as exc:
                trace["refused"] = f"参数不可编译：{exc}"
                rejected.append({"net": net, "proposal": proposal,
                                 "reason": trace["refused"], "stage": "params"})
                findings.append(finding)
                continue
            proposal.update(to=dest_net, value=value)
            # 参数/证据不成立时拒绝**动作**，但**不拒绝发现**：
            # 任务书 08 §3.B.4 明确禁止「靠全部拒绝消除误报」。
            reason = loop._evidence_problem(proposal) or extra_checks(view, card, proposal)
            if reason:
                trace["refused"] = reason
                rejected.append({"net": net, "proposal": proposal,
                                 "reason": reason, "stage": "evidence"})
                findings.append(finding)
                continue
            # 纯规划仿真：本计划绝不交给 execute_plan
            preview = gate_plan([proposal], view, allow_write=True, strict=True)
            plans.append(preview)
            if preview["rejectedWholePlan"]:
                trace["refused"] = preview["rejected"]
                rejected.append({"net": net, "proposal": proposal,
                                 "reason": (preview["rejected"] or [{}])[0].get("reason"),
                                 "stage": "gate"})
                findings.append(finding)
                continue
            findings.append(finding)
        except Exception as exc:
            errors.append(dict(net=net, reason=repr(exc)))
            if isinstance(exc, (TimeoutError, OSError)):
                break

    report.update(unreviewed=sorted(set(nets) - reviews.keys()),
                  unknown=[n for n, obj in reviews.items() if obj["verdict"] == UNKNOWN])
    report["finalized"] = not errors and not report["unreviewed"]
    report["eligible"] = bool(report["finalized"] and len(plans) == len(attempts) == 1
                              and not plans[0]["rejectedWholePlan"])
    # 分列通道：规则筛查不计模型命中
    report["channels"] = {
        "rawModel": {n: o for n, o in reviews.items()},
        "rawRating": dict(ratings),
        "ruleScreening": rule_screenings,
        "rejected": rejected,
        "pending": pending_items,
        "finalFindings": [f["id"] for f in findings],
        "note": ("原始模型判断、规则筛查、被拒发现、待查项、最终用户结论五条通道分列；"
                 "规则筛查不产生模型命中，评分只读 findings；"
                 "pending 既不计命中也不计误报"),
    }
    if writable and attempts and not report["eligible"]:
        report["execution"].update(ok=False,
                                   blockedReason="invalid, incomplete or multiple intents")
    if writable and report["eligible"]:
        if (source.rollback_after_verify is not True or not source.expected_identity
                or source.context_fingerprint() != base
                or time.monotonic() - start > SECONDS):
            report["execution"].update(ok=False, blockedReason="unsafe source or stale evidence")
        else:
            dump(dest / "before_execution.json", report)
            report["rollbackAfterVerify"] = source.rollback_after_verify
            outcome = loop._handle_propose(attempts[0])
            report["gateResult"] = outcome
            ex = report["execution"] = outcome.get("execution", dict(
                executed=False, ok=False,
                blockedReason=outcome.get("reason", "rejected")))
            record(report)
            dump(dest / "after_execution.json", report)
            feedback = {k: ex.get(k) for k in
                        ("executed", "status", "ok", "rollback", "stopWriting")}
            feedback["verification"] = {k: (ex.get("verification") or {}).get(k) for k in
                                        ("semanticRepairVerified", "ercErrorCount",
                                         "warningCount", "gatePassed",
                                         "netlistReadPassed", "expectedChangesPassed")}
            try:
                text = client.ask(FOLLOWUP, feedback, NEXT, "feedback")
                record(report, decode(text, NEXT))
            except Exception as exc:
                errors.append(dict(stage="feedback", reason=repr(exc)))
                report["finalized"] = False
    report["seconds"] = time.monotonic() - start
    report["cost"] = {k: sum(r.get(k, 0) for r in client.calls)
                      for k in ("prompt", "tokens", "seconds")}
    report["calls"] = len(client.calls) - 1
    dump(dest / "review.json", report)
    return report
