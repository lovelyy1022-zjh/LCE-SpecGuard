"""07 autonomous net review. Only the explicit host can provide a live source."""
from __future__ import annotations

import http.client
import json
import time
from pathlib import Path

from .operation_result import record
from .agent_loop import AgentLoop, LiveSource, SnapshotSource
from .evidence_gate import (GROUND_NETS, _prop, is_capacitor, is_ic, is_rail_name,
                            parse_farads_uf, parse_ohms, is_resistor, rail_voltage, gate_plan)
from .local_model import EXPECTED_MODEL, EXPECTED_DIGEST

OPTIONS = {"temperature": 0, "seed": 42, "num_predict": 130, "num_ctx": 2048}
LIMIT = 64
SECONDS = 900
TIMEOUT = 90


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


class Local:
    """Pinned loopback direct connection, no proxy, redirects, or retries."""
    def __init__(self, path):
        self.path = path
        self.calls = []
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
                if data["model"] != EXPECTED_MODEL or data.get("done_reason") != "stop":
                    raise ValueError("incomplete or wrong model")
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
               "format": schema, "messages": [{"role": "system", "content": system},
                    {"role": "user", "content": json.dumps(facts, ensure_ascii=False, separators=(",", ":"))}]}
        return self.request("chat", req, label)["message"]["content"]


def facts(view, net):
    pins, resistors, capacitors, domains = {}, [], [], {}
    for at in sorted(view.net_members(net)):
        des, pin = at.split(".", 1)
        comp = view.components[des]
        parts = view.pins_of(des)
        p, = [p for p in parts if str(p["pinNumber"]) == pin]
        if p["net"] != net:
            raise ValueError("netlist mismatch")
        pins[at] = p.get("pinName")
        if is_ic(des, comp):
            domains[des] = sorted({q["net"] for q in parts if is_rail_name(q.get("net"))})
        if is_resistor(comp) or is_capacitor(comp):
            far = [q.get("net") for q in parts if q is not p]
            obj = [des, _prop(comp, "Value", "value"), far]
            if is_resistor(comp):
                resistors.append(dict(ref=des, ohms=parse_ohms(obj[1]), other=far))
            else:
                capacitors.append(dict(ref=des, uF=parse_farads_uf(obj[1]), other=far, rating=_prop(comp, "Voltage Rating", "ratedVoltage") or (comp.get("extra") or {}).get("voltageRating")))
    card = {"net": net, "pins": pins, "IC_rails": domains,
            "supply_V": {n: rail_voltage(n) for n in sorted(view.nets) if is_rail_name(n)},
            "ground": sorted(set(view.nets) & set(GROUND_NETS)),
            "capacitors": capacitors, "resistors": resistors, "count": str(len(resistors))}
    if is_rail_name(net):
        card["logic_supply_pins"] = [p for p, label in pins.items()
                                     if str(label).upper().startswith(("VDD", "VCC"))]
        card["capacitance_nF"] = [None if c["uF"] is None else c["uF"]*1000 for c in capacitors]
    return card


def schema(**fields):
    return {"type": "object", "properties": {
        k: {"type": "string", **({"enum": v} if v else {})} for k, v in fields.items()},
        "required": list(fields), "additionalProperties": False}


SYSTEM = """Review this netlist. Preserve all connections. Submit one final verdict, citing one relevant pin (prefer IC) as at. Pin labels, IC rail connections and nominal volts from rail names are evidence. null means unknown, [] means none. """
BUS = """I2C open drain line. Copy count (resistor count) exactly first. Then submit your decision. Zero resistors: missing pull-up, propose add_pullup if same IC supply is known. With resistor to same supply and 1000..10000 ohms: compliant. Cite an IC pin in at."""
POWER = """Check logic supply bypass. No logic_supply_pins means NA for bypass. Check capacitance_nF: at least one capacitor to ground between 10 and 1000 nF is required per logic supply net. Otherwise report missing bypass. Known capacitor voltage rating must be at least 1.5 times rail voltage."""
SIGNAL = """Is there a high voltage driver connected directly to a lower voltage IC input? No driver/input pair: NA. Check IC rails."""
INTERFACE = """Compare IC_rails for signal endpoints. If a logic output drives a different lower voltage domain, report CROSS_DOMAIN at receiver. No pair of IC signal pins: NA. Ground is not a signal."""
CHOICES = {
    BUS: ["missing_pullup:add_pullup", "missing_pullup:report", "compliant:pullup_present", "bad_resistor:report"],
    POWER: ["BYPASS_PRESENT", "NO_BYPASS:add_decoupling", "NO_BYPASS:report", "LOW_RATING"],
    SIGNAL: ["SAME_DOMAIN", "CROSS_DOMAIN"],
}
UNKNOWN = "unknown"
NA = "NA"


def protocol(card):
    name = card["net"].upper()
    if any(h in name for h in ("I2C", "SCL", "SDA", "SMBUS")):
        task = BUS
    elif is_rail_name(name):
        task = POWER
    else:
        task = SIGNAL
    if (task == SIGNAL and name not in GROUND_NETS and len(card["IC_rails"]) >= 2):
        return SYSTEM + INTERFACE, schema(verdict=CHOICES[task]+[NA, UNKNOWN], at=list(card["pins"]))
    if task == BUS:
        return task, schema(count=["0","1","2+"], verdict=CHOICES[task]+[NA, UNKNOWN], at=list(card["pins"]))
    if task == POWER:
        return SYSTEM + task, schema(nF=None, verdict=CHOICES[task]+[NA, UNKNOWN], at=list(card["pins"]))
    return SYSTEM + task, schema(verdict=CHOICES[task]+[NA, UNKNOWN], at=list(card["pins"]))


SPECIFY = """Complete your repair intent. Choose the destination by role: IC_rails means the unique supply shared by every IC, ground means reference ground. Pull-ups connect to the shared IC supply, value in ohms (project range 4653 to 4747). Bypass capacitors connect to ground, in nF (10 to 1000). Select nominal value first. Use decline if unsure."""


def params(card):
    return schema(value=["10", "22", "47", "100", "220", "470", "1000", "2000",
                                  "2200", "4700", "5100", "10000", "100000", "220000", "decline"], to=["IC_rails", "ground", "decline"])

def details(card, obj):
    return {"net": card["net"], "decision": obj, "ground": card["ground"],
            "supply_V": card["supply_V"], "IC_rails": card["IC_rails"]}

CATEGORIES = {
    "missing_pullup:add_pullup": "missing_pullup",
    "missing_pullup:report": "missing_pullup",
    "bad_resistor:report": "bad_resistor",
    "NO_BYPASS:add_decoupling": "missing_decoupling",
    "NO_BYPASS:report": "missing_decoupling",
    "LOW_RATING": "insufficient_voltage_derating",
    "CROSS_DOMAIN": "over_voltage_direct_drive",
}
FOLLOWUP = """Read the transaction result. Decide whether to finish or escalate. Summarize verification and recovery in one sentence. No more writes."""
NEXT = schema(decision=["finish", "escalate"], summary=None)


def normalize(op, value):
    import re
    if not re.fullmatch(r"[0-9]{1,7}(?:[.][0-9]{1,5})?", value):
        raise ValueError("numeric value required")
    # The 06 stock catalog has one matching part per supported repair.
    if op == "add_pullup" and float(value) == 4700:
        return f"{float(value)/1000:g}k"
    if op == "add_decoupling" and float(value) == 100:
        return f"{float(value):g}nF"
    raise ValueError("no matching stock under project policy")


def extra_checks(view, proposal):
    n, dest, at = (proposal[k] for k in ("net", "to", "at"))
    d, pin = at.split(".", 1)
    if at not in view.net_members(n) or not is_ic(d, view.components[d]):
        return "IC anchor required"
    card = facts(view, n)
    if proposal["op"] == "add_pullup":
        if not card["IC_rails"] or any(v != [dest] for v in card["IC_rails"].values()):
            return "ambiguous or different IC supply"
        if card["resistors"] or rail_voltage(dest) is None:
            return "existing resistor or unknown voltage"
    elif proposal["op"] == "add_decoupling":
        if at not in card.get("logic_supply_pins", []) or dest not in card["ground"]:
            return "not a verified supply pin and ground"
        if any(c["uF"] is None for c in card["capacitors"]):
            return "unknown capacitance"
    else:
        return "unsupported operation"
    return None


def resolve_role(card, role):
    if role == "IC_rails":
        rails = list(card["IC_rails"].values())
        if rails and len(rails[0]) == 1 and all(r == rails[0] for r in rails):
            return rails[0][0]
    if role == "ground" and len(card["ground"]) == 1:
        return card["ground"][0]
    raise ValueError("unresolved or ambiguous destination")



def decode(raw, fmt):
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


def review(source, client, dest):
    """Run a bounded one-pass sweep. One defect per net and one live action maximum."""
    start = time.monotonic()
    loop = AgentLoop(source, client)
    context, _ = loop._dispatch("read_context", {})
    nets = context["nets"]
    writable = isinstance(source, LiveSource) and source.allow_write is True
    tools, errors, findings, attempts, plans, reviews = [], [], [], [], [], {}
    report = dict(context=context, writable=writable, tools=tools, failures=errors,
                  findings=findings, proposals=attempts, validation=plans, reviews=reviews,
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
            card = facts(source.view, net)
            if sorted(result["pins"]) != sorted(card["pins"]) or not card["pins"]:
                raise ValueError("pin evidence mismatch")
            trace = {"tool": "get_net_evidence", "result": result, "facts": card,
                     "id": f"N{i+1}", "fingerprint": source.context_fingerprint()}
            tools.append(trace)
            prompt, fmt = protocol(card)
            raw = trace["submission"] = client.ask(prompt, card, fmt, trace["id"])
            obj = decode(raw, fmt)
            verdict, at = obj["verdict"], obj["at"]
            if source.context_fingerprint() != base or trace["fingerprint"] != base:
                raise ValueError("expired evidence")
            if "count" in obj and obj["count"] != (card["count"] if len(card["resistors"]) < 2 else "2+"):
                raise ValueError("incorrect resistor count citation")
            reviews[net] = obj
            if verdict not in CATEGORIES:
                continue
            des, pin = at.split(".", 1)
            finding = dict(id=trace["id"], net=net, designator=des, pin=pin,
                           category=CATEGORIES[verdict], message=verdict, evidence=at)
            if "add_" not in verdict:
                finding["disposition"] = "manual: report only, no authorized repair intent"
                findings.append(finding)
                continue
            op = verdict.split(":")[1]
            proposal = dict(findingId=trace["id"], net=net, at=at, op=op,
                            evidence=at, reason=verdict)
            attempts.append(proposal)
            param_text = trace["parameters"] = client.ask(
                SPECIFY, details(card, obj), params(card), trace["id"]+"_params")
            args = decode(param_text, params(card))
            trace["declared"] = args
            if not args["to"] or not args["value"]:
                raise ValueError("cross-net or incomplete repair parameters")
            proposal.update(to=resolve_role(card, args["to"]), value=normalize(op, args["value"]))
            reason = loop._evidence_problem(proposal) or extra_checks(source.view, proposal)
            if reason:
                raise ValueError(reason)
            # Pure planning simulation. Never pass this plan to execute_plan.
            preview = gate_plan([proposal], source.view, allow_write=True, strict=True)
            plans.append(preview)
            if preview["rejectedWholePlan"]:
                trace["refused"] = preview["rejected"]
                continue
            findings.append(finding)
        except Exception as exc:
            errors.append(dict(net=net, reason=repr(exc)))
            if isinstance(exc, (TimeoutError, OSError)):
                break
    report.update(unreviewed=sorted(set(nets)-reviews.keys()),
                  unknown=[n for n, obj in reviews.items() if obj["verdict"] == UNKNOWN])
    report["finalized"] = not errors and not report["unreviewed"]
    report["eligible"] = bool(report["finalized"] and len(plans) == len(attempts) == 1
                              and not plans[0]["rejectedWholePlan"])
    if writable and attempts and not report["eligible"]:
        report["execution"].update(ok=False, blockedReason="invalid, incomplete or multiple intents")
    if writable and report["eligible"]:
        if (source.rollback_after_verify is not True or not source.expected_identity
                or source.context_fingerprint() != base or time.monotonic()-start > SECONDS):
            report["execution"].update(ok=False, blockedReason="unsafe source or stale evidence")
        else:
            dump(dest/"before_execution.json", report)
            # Fresh authorization, evidence, duplicate, identity, binding, reconstruction
            # and rollback checks all flow through 06. Never retry this call.
            report["rollbackAfterVerify"] = source.rollback_after_verify
            outcome = loop._handle_propose(attempts[0])
            report["gateResult"] = outcome
            ex = report["execution"] = outcome.get("execution", dict(
                executed=False, ok=False, blockedReason=outcome.get("reason", "rejected")))
            record(report)
            dump(dest/"after_execution.json", report)
            feedback = {k: ex.get(k) for k in ("executed", "status", "ok", "rollback", "stopWriting")}
            feedback["verification"] = {k: (ex.get("verification") or {}).get(k) for k in
                ("semanticRepairVerified", "ercErrorCount", "warningCount", "gatePassed",
                 "netlistReadPassed", "expectedChangesPassed")}
            try:
                text = client.ask(FOLLOWUP, feedback, NEXT, "feedback")
                record(report, decode(text, NEXT))
            except Exception as exc:
                errors.append(dict(stage="feedback", reason=repr(exc)))
                report["finalized"] = False
    report["seconds"] = time.monotonic()-start
    report["cost"] = {k: sum(r.get(k, 0) for r in client.calls) for k in ("prompt", "tokens", "seconds")}
    report["calls"] = len(client.calls)-1
    dump(dest/"review.json", report)
    return report
