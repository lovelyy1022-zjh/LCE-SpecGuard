"""Read-only 09 extension. Keep verified first answers out of the second question."""
import json
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parents[1] / "integrated09"
sys.path.insert(0, str(BASE))
from agent import (Review, candidates, check_load, compare, connections, filter_request,
                   legacy, proto, require, supply_input_pins, unpack)
from current.review import Catalog
from lce_specguard09r1.evidence import ratings
from lce_specguard09r1.review09 import parse_rating
from lce_specguard09r2.review09 import conflicts, PENDING

VERSION = "09.focused.1"
KNOWN = {"LOW_RATING", "RATING_SUFFICIENT"}


def question(system, data, shape, fmt):
    proto.check(data, shape)
    content = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return dict(model=legacy.EXPECTED_MODEL, options=dict(legacy.OPTIONS), stream=False,
                think=False, format=fmt, messages=[dict(role="system", content=system),
                                                  dict(role="user", content=content)])


def filter_again(view, path):
    req = filter_request(view, path, second=True)
    # Keep every pin on the net selectable. A wrong citation remains observable.
    req["messages"][0]["content"] += (
        " Answer only the loads listed now. Copy at1 from the first load's supply field,"
        " at2 from the second if present, and so on. Capacitor terminals are evidence only."
        " A null return net is unknown.")
    return req


def rating_again(rows):
    parts = [dict(proto.spec(x), terminals=x["pins"], supplyPins=x["supplyPins"],
                  supplyV=x["railV"], minimumV=x["thresholdV"]) for x in rows]
    shape = dict(proto.SPEC, terminals=[proto.PIN], supplyPins=["s"], supplyV="n", minimumV="n")
    return question(
        "Compare each capacitor ratingV to its project minimumV (1.5 times supplyV). "
        "Use LOW_RATING below minimumV, RATING_SUFFICIENT at or above it, "
        "RATING_UNKNOWN for null. Cite each endpoint and evidence code once as at@citation@verdict.",
        dict(parts=parts), dict(parts=[shape]), proto.rating_schema(rows))


def loads_on(view, net):
    caps = candidates(view, net)
    return [check_load(view, net, p, caps) for p in supply_input_pins(view, net)]


def missing_evidence(view, card, task):
    """Require a usable common supply or actual load returns before challenging abstention."""
    if task == "bus":
        dom = card["domainEvidence"]
        if not card["icPins"] or dom["icsWithoutDomain"] or set(dom["pins"]) != set(card["icPins"]):
            return "incomplete-bus-domain"
        try:
            legacy.resolve_role(card, "supply")
        except ValueError:
            return "ambiguous-supply"
        if any(x["ohms"] is None or len(x["other"]) != 1 or not x["other"][0]
               or len(view.pins_of(x["ref"])) != 2 for x in card["resistors"]):
            return "incomplete-resistor"
    else:
        loads = loads_on(view, card["net"])
        returns = {x["returnNet"] for x in loads}
        if (not loads or None in returns or len(returns) != 1 or
                returns != set(card["capacitorScreening"]["referenceNets"])):
            return "ambiguous-return"
        if any(c["status"] == "ambiguous-package" for c in candidates(view, card["net"])):
            return "ambiguous-package"
        if any(x["nF"] is None and x["crossesReturnNet"]
               for x in card["capacitorScreening"]["perCapacitor"]):
            return "unknown-capacitance"
    return None


def circuit_again(view, card, task):
    facts = proto.project(card)
    if task == "bus":
        rules = ("Cite an IC bus pin. Count resistors on the bus as 0, 1 or 2+. "
                 "Check the opposite net against the common device supply and compare ohms "
                 "with the inclusive range. Distinguish missing_pullup, bad_resistor and "
                 "compliant:pullup_present. Use unknown if evidence is incomplete.")
        data = dict(net=card["net"], devices=card["icPins"],
                    resistors=facts["resistors"], rangeOhms=card["thresholds"]["pullupRangeOhms"])
        data["supplies"] = [dict(ref=r, rails=list(n)) for r, n in sorted(card["domains"]["byIC"].items())]
        shape = dict(net="s", devices=["s"], supplies=[dict(ref="s", rails=["s"])],
                     resistors=proto.CONNECTIONS["resistors"], rangeOhms=["n"])
        refs = {x["ref"] for x in data["resistors"]}
    else:
        rules = ("Cite a load supply pin. Check each capacitor across this net and the return. "
                 "At least one single part inside the inclusive nF range gives BYPASS_PRESENT. "
                 "Otherwise use missing_decoupling or evidence_missing when facts are incomplete.")
        data = dict(net=card["net"], loads=facts["loads"], caps=facts["caps"],
                    rangeNF=card["thresholds"]["decouplingWindowNF"])
        shape = dict(net="s", loads=["s"], caps=proto.CONNECTIONS["caps"], rangeNF=["n"])
        refs = {x["ref"] for x in data["caps"]}
    refs.update(at.split(".")[0] for at in (data["devices"] if task == "bus" else data["loads"]))
    data["pins"] = [p for ref in sorted(refs) for p in connections(view, ref)]
    shape["pins"] = [proto.PIN]
    return question(rules, data, shape, proto.net_schema(card))


class FocusedReview(Review):
    def __init__(self, raw, client, library=None):
        super().__init__(raw, client, library or Catalog())
        self.run.update(version=VERSION, catalogVersion="09.supplement.1", ready=False)

    def followup(self, t, build, rating=False):
        parent = t["id"] + ("_rating" if rating else "")
        label = parent + "_reanswer"
        log = self.run["requests"]
        require(not any(r["label"] == label for r in log), "second recheck blocked")
        require(len(log) < legacy.LIMIT * 4 + 1 and time.monotonic() - self.start < legacy.SECONDS,
                "budget exhausted")
        req = proto.guard(build(), build())
        row = dict(label=label, phase="rating_again" if rating else "again", parent=parent, request=req)
        log.append(row)
        try:
            row["raw"] = self.client.respond(req, label)
            row["parsed"] = legacy.decode(row["raw"], req["format"])
            return row["parsed"]
        except Exception as exc:
            row["error"] = repr(exc)
            raise

    def diagnose(self, t):
        card, net = t["facts"], t["net"]
        require((net in self.paths) == bool(card["inputFilterPath"]["applies"]), "input role mismatch")
        if net in self.paths:
            return self.input_net(t, self.paths[net])
        task = legacy.classify(card)
        if task not in ("bus", "power"):
            return super().diagnose(t)
        first = t["first"] = self.ask(t, "first")
        self.run["reviews"][net] = first
        gap = missing_evidence(self.view, card, task)
        issues = conflicts(card, first)
        final = first
        if not gap and (issues or first["verdict"] in PENDING):
            rc = t["recheck"] = dict(state="incomplete", conflicts=issues or ["abstention"], second=None)
            def build():
                return circuit_again(self.view, card, task)
            rc["call"] = dict(tool="component_pins", parent=t["id"], net=net,
                              result=json.loads(build()["messages"][1]["content"]))
            final = rc["second"] = self.followup(t, build)
            issues = rc["remaining"] = conflicts(card, final)
            rc["state"] = "unresolved" if issues or final["verdict"] in PENDING else "consistent"
        t["final"] = final
        v, at = final["verdict"], final["at"]
        if gap or issues or v in PENDING:
            self.run["unresolved"].append(t["id"])
            self.run["pending"].append(dict(parent=t["id"], net=net, at=at,
                reason=gap or ",".join(issues) or v, nextStep="核对器件引脚、供电、回流与阻容值。"))
        if v in legacy.CATEGORIES:
            category = legacy.CATEGORIES[v]
            confirmed = not issues and not gap
            ref, pin = at.split(".", 1)
            self.run["findings"].append(dict(id=t["id"], category=category, net=net, evidence=at,
                confirmed=confirmed, designator=ref, pin=pin, message=v))
            if confirmed and category in legacy.REPAIR_OPS:
                self.action(t, legacy.REPAIR_OPS[category])

    def input_net(self, t, path):
        card, net = t["facts"], t["net"]
        loads = path["loads"]
        card["returnNets"] = sorted({x["returnNet"] for x in loads if x["returnNet"]})
        card["inputFilterPath"] = dict(applies=True, entry=path["entry"], loads=loads,
                                       returnNets=card["returnNets"])
        card.pop("capacitorScreening", None)
        first = t["first"] = self.ask_filter(t)
        self.run["reviews"][net] = first
        checks = t["firstChecks"] = compare(first, path)
        kept = {a["at"]: (a, c) for a, c in zip(first, checks) if c in ("consistent", "unresolved")}
        targets = [x for x in loads if x["at"] not in kept]
        origin = t["answerSource"] = {at: "first" for at in kept}
        if targets:
            sub = dict(path, loads=targets)
            rc = t["recheck"] = dict(state="incomplete", conflicts=checks, second=None,
                                     targets=[x["at"] for x in targets], retained=sorted(kept))
            try:
                def build():
                    return filter_again(self.view, sub)
                rc["call"] = dict(tool="component_pins", net=net, parent=t["id"],
                                  result=json.loads(build()["messages"][1]["content"])["pins"])
                second = rc["second"] = unpack(self.followup(t, build), sub)
                remaining = rc["remaining"] = compare(second, sub)
                for answer, status in zip(second, remaining):
                    at = answer["at"]
                    if at in rc["targets"] and status != "duplicate":
                        kept[at] = answer, status
                        origin[at] = "second"
                rc["state"] = "consistent" if set(remaining) == {"consistent"} else "unresolved"
            except Exception as exc:
                rc["error"] = repr(exc)
                self.run["failures"].append(dict(parent=t["id"], net=net, stage="filter-again", error=repr(exc)))
        t["final"], t["finalChecks"] = [], []
        for load in loads:
            at = load["at"]
            answer, status = kept.get(at, (None, "unanswered"))
            if answer:
                t["final"].append(answer)
                t["finalChecks"].append(status)
            if status != "consistent":
                self.pending(t, at, status)
            elif answer["verdict"] == "missing_input_capacitor":
                ref, pin = at.split(".", 1)
                self.run["findings"].append(dict(id=t["id"]+"_"+at, parent=t["id"], net=net,
                    category=answer["verdict"], evidence=at, confirmed=True, designator=ref,
                    pin=pin, message=answer["verdict"]))
        if len(kept) != len(loads) or set(t["finalChecks"]) != {"consistent"}:
            self.run["unresolved"].append(t["id"])

    def rating_rows(self, t, targets=None):
        card, net = t["facts"], t["net"]
        loads = self.paths[net]["loads"] if net in self.paths else loads_on(self.view, net)
        indices = {c["ref"]: i for i, c in enumerate(card["capacitors"], 1)}
        if targets is not None:
            card = dict(card, capacitors=[c for c in card["capacitors"] if c["ref"] in targets])
        rows = ratings(self.view, card, self.lib, t["id"] + "_rating")
        for x in rows:
            x["citation"] = "E" + str(indices[x["ref"]])
            x["supplyPins"] = sorted(p["at"] for p in loads if x["ref"] in p["matched"])
            q = x["source"]
            if not x["supplyPins"]:
                x["source"] = dict(q, status="unbound-return", valueV=None, manufacturerVerified=False)
                x["screen"] = "RATING_UNKNOWN"
            elif q["valueV"] is not None:
                require(q["status"] == "manufacturer" and q["manufacturerVerified"] is True,
                        "unverified voltage")
        return rows

    def rate(self, t):
        parent, net = t["id"] + "_rating", t["net"]
        try:
            rows = self.rating_rows(t)
        except Exception as exc:
            self.fail(t, "rating", exc)
            self.run["pending"].append(dict(parent=parent, net=net, reason="invalid-rating-evidence",
                                            nextStep="核对电容端点和原件。"))
            return
        if not rows:
            return
        rec = self.run["ratings"][net] = dict(parent=parent, net=net, items=rows, triggered=False,
            resolved=False, state="incomplete", lookup=None, second=None, answerSource={},
            answers={}, final={x["at"]: "pending" for x in rows})
        try:
            first = rec["first"] = parse_rating(self.ask(t, "rating", rows=rows), rows)
            disputed = []
            for x in rows:
                at = x["at"]
                v = first[at]["verdict"]
                if v != x["screen"] and (v in KNOWN or x["screen"] in KNOWN):
                    disputed.append(x)
                else:
                    rec["answers"][at] = first[at]
                    rec["answerSource"][at] = "first"
            rec["conflicts"] = [x["at"] for x in disputed]
            if disputed:
                rec["triggered"] = True
                extra = self.rating_rows(t, {x["ref"] for x in disputed})
                rec["lookup"] = dict(tool="spec_locate_many", parent=parent, items=extra)
                require(extra == disputed, "source or object changed during recheck")
                obj = self.followup(t, lambda: rating_again(extra), rating=True)
                second = rec["second"] = parse_rating(obj, extra)
                rec["answers"].update(second)
                rec["answerSource"].update(dict.fromkeys(second, "second"))
        except Exception as exc:
            rec["error"] = repr(exc)
            self.fail(t, "rating", exc)
        for x in rows:
            at = x["at"]
            v = rec["answers"].get(at, {}).get("verdict")
            if v in KNOWN:
                rec["final"][at] = v if v == x["screen"] else "conflict"
            if rec["final"][at] not in KNOWN:
                self.run["pending"].append(dict(parent=parent, net=net, at=at, reason=rec["final"][at],
                    nextStep="核对该完整料号的厂家原件、供电电压和回流端。"))
        rec["resolved"] = all(v in KNOWN for v in rec["final"].values())
        if "error" not in rec:
            rec["state"] = "supported" if rec["resolved"] else ("unresolved" if rec["triggered"] else "pending")
            if rec["triggered"] and not rec["resolved"]:
                self.run["unresolved"].append(parent)
